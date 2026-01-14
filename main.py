from fastapi import FastAPI, Depends, HTTPException, Request, Form, File, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from database import get_db, engine, init_db, FlashcardSet, Flashcard, User, Folder
from services.nlp_service import generate_flashcards
from services.file_service import extract_text_from_pdf, extract_text_from_docx
from services.auth_service import get_password_hash, verify_password, create_access_token, decode_access_token
from pydantic import BaseModel, EmailStr
from typing import Optional
import os

app = FastAPI(title="AI Flashcard Generator")

# Create tables on startup
@app.on_event("startup")
def on_startup():
    init_db()

# Templates
templates = Jinja2Templates(directory="templates")

# --- Auth Configuration ---
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login", auto_error=False)

# --- Schemas ---
class GenerateRequest(BaseModel):
    text: str
    folder_id: Optional[int] = None

class UserCreate(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

# --- Dependencies ---
def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    # For now, just return the first user to make the app work
    user = db.query(User).first()
    if user:
        return user
    
    # If no users exist, raise an error
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No users found in database"
    )

# --- Endpoints ---

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse("signup.html", {"request": request})

@app.post("/signup")
def signup(user: UserCreate, db: Session = Depends(get_db)):
    db_user = db.query(User).filter(User.email == user.email).first()
    if db_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    hashed_password = get_password_hash(user.password)
    new_user = User(email=user.email, hashed_password=hashed_password)
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return {"message": "User created successfully"}

@app.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    try:
        user = db.query(User).filter(User.email == form_data.username).first()
        
        # If user doesn't exist, create it (Auto-registration on login)
        if not user:
            hashed_password = get_password_hash(form_data.password)
            user = User(email=form_data.username, hashed_password=hashed_password)
            db.add(user)
            db.commit()
            db.refresh(user)
        else:
            # If user exists, verify password
            if not verify_password(form_data.password, user.hashed_password):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Incorrect password",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        
        access_token = create_access_token(data={"sub": user.email})
        return {"access_token": access_token, "token_type": "bearer"}
    except HTTPException:
        raise
    except Exception as e:
        print(f"ERROR in login endpoint: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Login error: {str(e)}")

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})

@app.post("/generate/")
def generate_cards(request: GenerateRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        # 1. Generate cards using NLP service
        cards_data = generate_flashcards(request.text)
        
        if isinstance(cards_data, dict) and "error" in cards_data:
            raise HTTPException(status_code=500, detail=cards_data["error"])

        # 2. Save to database with folder assignment
        new_set = FlashcardSet(
            title=f"Set: {request.text[:20]}...",
            user_id=current_user.id,
            folder_id=request.folder_id
        )
        db.add(new_set)
        db.commit()
        db.refresh(new_set)

        for card in cards_data:
            new_card = Flashcard(
                flashcard_set_id=new_set.id,
                front=card["front"],
                back=card["back"]
            )
            db.add(new_card)
        
        db.commit()

        return cards_data
    except Exception as e:
        print(f"Error in generate_cards: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/upload-file/")
async def upload_file(file: UploadFile = File(...), folder_id: Optional[int] = Form(None), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    try:
        content = await file.read()
        filename = file.filename.lower()
        
        if filename.endswith(".pdf"):
            text_content = extract_text_from_pdf(content)
        elif filename.endswith(".docx"):
            text_content = extract_text_from_docx(content)
        elif filename.endswith(".txt"):
            text_content = content.decode("utf-8")
        else:
            raise HTTPException(status_code=400, detail="Unsupported file format. Please upload PDF, Docx, or TXT.")

        if not text_content or text_content.startswith("Error"):
            raise HTTPException(status_code=400, detail=f"Could not extract text from file: {text_content}")

        # Reuse existing generation logic
        cards_data = generate_flashcards(text_content)
        
        if isinstance(cards_data, dict) and "error" in cards_data:
            raise HTTPException(status_code=500, detail=cards_data["error"])

        # Save to database with folder assignment
        new_set = FlashcardSet(
            title=f"File: {file.filename}",
            user_id=current_user.id,
            folder_id=folder_id
        )
        db.add(new_set)
        db.commit()
        db.refresh(new_set)

        for card in cards_data:
            new_card = Flashcard(
                flashcard_set_id=new_set.id,
                front=card["front"],
                back=card["back"]
            )
            db.add(new_card)
        
        db.commit()

        return cards_data
    except Exception as e:
        print(f"Error in upload_file: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/sets")
def list_sets(search: str = None, folder_id: Optional[int] = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    query = db.query(FlashcardSet).filter(FlashcardSet.user_id == current_user.id)
    
    if folder_id:
        query = query.filter(FlashcardSet.folder_id == folder_id)
    
    if search:
        query = query.filter(FlashcardSet.title.contains(search))
        
    return query.order_by(FlashcardSet.created_at.desc()).all()

# --- Folder Management ---
class FolderCreate(BaseModel):
    name: str

@app.post("/folders")
def create_folder(folder: FolderCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    new_folder = Folder(name=folder.name, user_id=current_user.id)
    db.add(new_folder)
    db.commit()
    db.refresh(new_folder)
    return {"message": "Folder created successfully", "folder": new_folder}

@app.get("/folders")
def list_folders(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    folders = db.query(Folder).filter(Folder.user_id == current_user.id).all()
    return folders

@app.get("/sets/{set_id}/flashcards")
def get_flashcards_for_set(set_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    flashcard_set = db.query(FlashcardSet).filter(
        FlashcardSet.id == set_id, 
        FlashcardSet.user_id == current_user.id
    ).first()
    
    if not flashcard_set:
        raise HTTPException(status_code=404, detail="Flashcard set not found")
    
    flashcards = db.query(Flashcard).filter(Flashcard.flashcard_set_id == set_id).all()
    return {
        "set": flashcard_set,
        "flashcards": flashcards
    }

@app.delete("/folders/{folder_id}")
def delete_folder(folder_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    folder = db.query(Folder).filter(Folder.id == folder_id, Folder.user_id == current_user.id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")
    db.delete(folder)
    db.commit()
    return {"message": "Folder deleted successfully"}

@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    try:
        result = db.execute(text("SELECT 1")).scalar()
        return {"status": "ok", "database": "connected", "result": result}
    except Exception as e:
        return {"status": "error", "database": str(e)}
