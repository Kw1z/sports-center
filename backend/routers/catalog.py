from validation import IntId, BigId
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from models import Service, Staff
from schemas import ServiceResponse, TrainerResponse
from dependencies import get_db


router = APIRouter()


@router.get(
    "/api/services",
    response_model=list[ServiceResponse]
)
def get_services(db: Session = Depends(get_db)):
    services = db.scalars(
        select(Service)
        .where(Service.is_active.is_(True))
        .order_by(Service.id)
    ).all()

    return services


@router.get(
    "/api/services/{service_id}",
    response_model=ServiceResponse
)
def get_service(
    service_id: IntId,
    db: Session = Depends(get_db)
):
    service = db.get(Service, service_id)

    if service is None or not service.is_active:
        raise HTTPException(
            status_code=404,
            detail="Услуга не найдена"
        )

    return service


# Публичный список тренеров для Frontend BluePulse
@router.get(
    "/api/trainers",
    response_model=list[TrainerResponse]
)
def get_trainers(
    db: Session = Depends(get_db)
):
    trainers = db.scalars(
        select(Staff)
        .where(
            Staff.is_active.is_(True),
            func.staff_available(Staff.id),
            Staff.code.is_not(None),
            Staff.direction.is_not(None),
            Staff.specialization.is_not(None),
            Staff.experience_years.is_not(None),
            Staff.description.is_not(None)
        )
        .order_by(Staff.id)
    ).all()

    return trainers
