from fastapi import APIRouter, Depends, UploadFile
from services.face_search_service import FaceSearch, FaceSearchResponse, DetectFacesResponse
from utils.investigation_decorator import save_investigation
from utils.uploads import limited_file

router = APIRouter(prefix="/api/face-search")
face_search = FaceSearch()
face_image = limited_file("image", 20 * 1024 * 1024, "The picture is too large (max 20 MB)")

@router.post("/detect-faces")
async def detect_faces(image: UploadFile = Depends(face_image)) -> DetectFacesResponse:
    response = await face_search.detect_faces(image)
    return response

@router.post("/search")
@save_investigation(service_name="face_search", method_name="search_faces")
async def search(image: UploadFile = Depends(face_image)) -> FaceSearchResponse:
    response = await face_search.search(image)
    return response
