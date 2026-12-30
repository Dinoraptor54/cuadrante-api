# -*- coding: utf-8 -*-
"""
Router de empleados
Endpoints para consultar información de empleados
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from typing import Optional, List
import sys
import os

sys.path.append('..')
from routers.auth import get_current_user
from routers.turnos import cargar_datos_desktop
from models import sql_models
from models.database import get_db
from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

router = APIRouter()


# Modelos
class PerfilEmpleado(BaseModel):
    nombre: str
    email: str
    categoria: str
    fecha_alta: Optional[str] = None
    telefono: Optional[str] = None


class EmpleadoResponse(BaseModel):
    id: int
    nombre_completo: str
    email: Optional[str] = None
    categoria: str

    model_config = ConfigDict(from_attributes=True)


class CoberturaMesResponse(BaseModel):
    mes: int
    tiene_cuadrante: bool
    estado: str
    turnos: int
    turnos_validos: int
    horas: float


class CoberturaEmpleadoResponse(BaseModel):
    id: int
    nombre_completo: str
    email: Optional[str] = None
    meses: List[CoberturaMesResponse]
    meses_con_cuadrante: int
    meses_sin_cuadrante: int
    cobertura_porcentaje: float


class ResumenCoberturaResponse(BaseModel):
    total_empleados: int
    empleados_con_cuadrante: int
    empleados_sin_cuadrante: int
    meses_con_cuadrante: int
    meses_sin_cuadrante: int
    cobertura_porcentaje: float


class CoberturaAnualResponse(BaseModel):
    anio: int
    meses: List[int]
    empleados: List[CoberturaEmpleadoResponse]
    resumen: ResumenCoberturaResponse


# Endpoints
@router.get("/", response_model=list[EmpleadoResponse])
async def listar_empleados(
    skip: int = 0,
    limit: Optional[int] = Query(default=None),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Listar catálogo completo; paginación solo si se solicita limit explícito."""
    from utils.validators import PaginationValidator
    from utils.error_handlers import ValidationError
    from fastapi import HTTPException
    try:
        PaginationValidator.validate_pagination(skip, limit if limit is not None else 50)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    query = db.query(sql_models.Empleado).order_by(
        sql_models.Empleado.id.asc(),
        sql_models.Empleado.nombre_completo.asc(),
    )
    if limit is not None:
        query = query.offset(skip).limit(limit)
    elif skip != 0:
        raise HTTPException(status_code=400, detail="skip requiere limit explícito")
    empleados = query.all()
    return empleados


@router.get("/cobertura/{anio}", response_model=CoberturaAnualResponse)
async def cobertura_anual(
    anio: int,
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db),
):
    """Matriz 1-12 por empleado desde el catálogo completo con LEFT JOIN de turnos."""
    from fastapi import HTTPException
    from utils.validators import DateValidator
    from utils.error_handlers import ValidationError

    try:
        DateValidator.validate_year(anio)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    role = current_user.get("rol") or current_user.get("role")
    if role != "coordinador":
        raise HTTPException(status_code=403, detail="Solo coordinadores pueden consultar cobertura anual")

    turno = sql_models.Turno
    empleado = sql_models.Empleado
    valid_turno = case(
        (
            and_(
                turno.codigo_turno.is_not(None),
                func.trim(turno.codigo_turno) != "",
            ),
            1,
        ),
        else_=0,
    )

    rows = (
        db.query(
            empleado.id.label("empleado_id"),
            empleado.nombre_completo,
            empleado.email,
            turno.mes.label("mes"),
            func.count(turno.id).label("turnos"),
            func.coalesce(func.sum(valid_turno), 0).label("turnos_validos"),
            func.coalesce(func.sum(turno.horas_trabajadas), 0).label("horas"),
        )
        .select_from(empleado)
        .outerjoin(
            turno,
            and_(
                turno.empleado_id == empleado.id,
                turno.anio == anio,
            ),
        )
        .group_by(
            empleado.id,
            empleado.nombre_completo,
            empleado.email,
            turno.mes,
        )
        .order_by(empleado.id.asc(), empleado.nombre_completo.asc(), turno.mes.asc())
        .all()
    )

    employee_map = {}
    for row in rows:
        employee_map.setdefault(
            row.empleado_id,
            {
                "id": row.empleado_id,
                "nombre_completo": row.nombre_completo,
                "email": row.email,
                "por_mes": {},
            },
        )
        if row.mes is not None:
            employee_map[row.empleado_id]["por_mes"][int(row.mes)] = {
                "turnos": int(row.turnos or 0),
                "turnos_validos": int(row.turnos_validos or 0),
                "horas": float(row.horas or 0),
            }

    empleados = []
    meses_con_cuadrante = 0
    empleados_con_cuadrante = 0
    for employee in employee_map.values():
        meses = []
        con_cuadrante = 0
        for mes in range(1, 13):
            stats = employee["por_mes"].get(mes, {})
            turnos = stats.get("turnos", 0)
            turnos_validos = stats.get("turnos_validos", 0)
            horas = stats.get("horas", 0)
            tiene = turnos_validos > 0 or horas > 0
            if tiene:
                con_cuadrante += 1
            meses.append({
                "mes": mes,
                "tiene_cuadrante": tiene,
                "estado": "Cuadrante" if tiene else "Sin cuadrante",
                "turnos": turnos,
                "turnos_validos": turnos_validos,
                "horas": horas,
            })
        meses_con_cuadrante += con_cuadrante
        if con_cuadrante:
            empleados_con_cuadrante += 1
        empleados.append({
            "id": employee["id"],
            "nombre_completo": employee["nombre_completo"],
            "email": employee["email"],
            "meses": meses,
            "meses_con_cuadrante": con_cuadrante,
            "meses_sin_cuadrante": 12 - con_cuadrante,
            "cobertura_porcentaje": round(con_cuadrante * 100 / 12, 1),
        })

    total_empleados = len(empleados)
    total_meses = total_empleados * 12
    return {
        "anio": anio,
        "meses": list(range(1, 13)),
        "empleados": empleados,
        "resumen": {
            "total_empleados": total_empleados,
            "empleados_con_cuadrante": empleados_con_cuadrante,
            "empleados_sin_cuadrante": total_empleados - empleados_con_cuadrante,
            "meses_con_cuadrante": meses_con_cuadrante,
            "meses_sin_cuadrante": total_meses - meses_con_cuadrante,
            "cobertura_porcentaje": round(meses_con_cuadrante * 100 / total_meses, 1) if total_meses else 0,
        },
    }


@router.get("/perfil", response_model=PerfilEmpleado)
async def get_perfil(current_user: dict = Depends(get_current_user)):
    """
    Obtiene el perfil del empleado actual
    """
    empleados = cargar_datos_desktop("empleados.json")
    nombre = current_user.get("nombre")
    
    empleado_data = empleados.get(nombre, {})
    
    return PerfilEmpleado(
        nombre=nombre,
        email=empleado_data.get("email", current_user.get("email")),
        categoria=empleado_data.get("categoria", "Vigilante de Seguridad"),
        fecha_alta=empleado_data.get("fecha_alta"),
        telefono=empleado_data.get("telefono")
    )


from services import empleados_service

class BalanceResponse(BaseModel):
    anio: int
    total_horas_trabajadas: float
    horas_convenio: float
    balance_horas: float
    dias_trabajados: int
    dias_vacaciones: int
    dias_baja: int

@router.get("/balance/{anio}", response_model=BalanceResponse)
async def get_balance_anual(
    anio: int,
    id_empleado: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Obtiene el balance de horas del año.
    Si se proporciona id_empleado y el usuario es coordinador, devuelve el de ese empleado.
    De lo contrario, devuelve el del usuario actual.
    """
    # Validar año
    from utils.validators import DateValidator
    from utils.error_handlers import ValidationError
    try:
        DateValidator.validate_year(anio)
    except ValidationError as e:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail=str(e))

    # Determinar qué empleado consultar (usa "rol" y admite "role" por compatibilidad)
    user_role = current_user.get("rol") or current_user.get("role")
    if id_empleado is not None and user_role == "coordinador":
        empleado = db.query(sql_models.Empleado).filter(sql_models.Empleado.id == id_empleado).first()
    else:
        # 1. Obtener usuario de BD para tener su ID
        from services import auth_service
        user_db = auth_service.get_user_by_email(db, current_user['email'])
        if not user_db:
             # Fallback si por alguna razón extraña no está en BD pero tiene token
            return BalanceResponse(
                anio=anio,
                total_horas_trabajadas=0,
                horas_convenio=1768,
                balance_horas=0,
                dias_trabajados=0,
                dias_vacaciones=0,
                dias_baja=0
            )
        
        # Buscar el Empleado asociado al User
        empleado = db.query(sql_models.Empleado).filter(
            sql_models.Empleado.nombre_completo == user_db.full_name
        ).first()
    
    if not empleado:
         return BalanceResponse(
            anio=anio,
            total_horas_trabajadas=0,
            horas_convenio=1768,
            balance_horas=0,
            dias_trabajados=0,
            dias_vacaciones=0,
            dias_baja=0
        )

    balance = empleados_service.calcular_balance_anual(db, empleado.id, anio)
    return BalanceResponse(**balance)


# Modelos adicionales
class UpdateProfileRequest(BaseModel):
    nombre: Optional[str] = None
    apellido: Optional[str] = None
    email: Optional[str] = None
    telefono: Optional[str] = None


class BalanceMensualResponse(BaseModel):
    anio: int
    mes: int
    total_horas_trabajadas: float
    horas_convenio: float
    balance_horas: float
    dias_trabajados: int
    horas_nocturnas: float
    horas_festivas: float


# Endpoint adicional: mi-perfil (alias de /perfil)
@router.get("/mi-perfil", response_model=PerfilEmpleado)
async def get_mi_perfil(current_user: dict = Depends(get_current_user)):
    """
    Obtiene el perfil del empleado actual (alias de /perfil)
    """
    empleados = cargar_datos_desktop("empleados.json")
    nombre = current_user.get("nombre")
    
    empleado_data = empleados.get(nombre, {})
    
    return PerfilEmpleado(
        nombre=nombre,
        email=empleado_data.get("email", current_user.get("email")),
        categoria=empleado_data.get("categoria", "Vigilante de Seguridad"),
        fecha_alta=empleado_data.get("fecha_alta"),
        telefono=empleado_data.get("telefono")
    )


@router.put("/actualizar-perfil")
async def actualizar_perfil(
    profile_update: UpdateProfileRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Actualiza el perfil del empleado actual
    """
    from services import auth_service
    from fastapi import HTTPException
    
    # Obtener usuario autenticado (sin fallbacks inseguros ni auto-creación)
    user = auth_service.get_user_by_email(db, current_user['email'])
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    
    # Validar email si se proporciona
    if profile_update.email:
        from utils.validators import EmailValidator
        try:
            EmailValidator.validate_email(profile_update.email)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
    
    # Actualizar campos si se proporcionan
    if profile_update.nombre or profile_update.apellido:
        nombre_parts = []
        if profile_update.nombre:
            nombre_parts.append(profile_update.nombre)
        if profile_update.apellido:
            nombre_parts.append(profile_update.apellido)
        if nombre_parts:
            user.full_name = " ".join(nombre_parts)
    
    if profile_update.email:
        # Verificar que el email no esté en uso
        existing = auth_service.get_user_by_email(db, profile_update.email)
        if existing and existing.id != user.id:
            raise HTTPException(status_code=400, detail="El email ya está en uso")
        user.email = profile_update.email
    
    db.commit()
    db.refresh(user)
    
    return {
        "message": "Perfil actualizado correctamente",
        "email": user.email,
        "nombre": user.full_name
    }


@router.get("/balance/{anio}/{mes}", response_model=BalanceMensualResponse)
async def get_balance_mensual(
    anio: int,
    mes: int,
    id_empleado: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Obtiene el balance de horas de un mes específico.
    Si se proporciona id_empleado y el usuario es coordinador, devuelve el de ese empleado.
    De lo contrario, devuelve el del usuario actual.
    """
    from fastapi import HTTPException
    from services import auth_service
    from utils.validators import DateValidator
    
    # Validar mes
    try:
        DateValidator.validate_month(mes)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    # Validar año
    try:
        DateValidator.validate_year(anio)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    # Determinar qué empleado consultar (usa "rol" y admite "role" por compatibilidad)
    user_role = current_user.get("rol") or current_user.get("role")
    if id_empleado is not None and user_role == "coordinador":
        empleado = db.query(sql_models.Empleado).filter(sql_models.Empleado.id == id_empleado).first()
    else:
        # Obtener usuario de BD
        user_db = auth_service.get_user_by_email(db, current_user['email'])
        if not user_db:
            return BalanceMensualResponse(
                anio=anio,
                mes=mes,
                total_horas_trabajadas=0.0,
                horas_convenio=147.3,  # Aproximado mensual (1768/12)
                balance_horas=0.0,
                dias_trabajados=0,
                horas_nocturnas=0.0,
                horas_festivas=0.0
            )
        
        # Buscar empleado asociado
        empleado = db.query(sql_models.Empleado).filter(
            sql_models.Empleado.nombre_completo == user_db.full_name
        ).first()
    
    if not empleado:
        return BalanceMensualResponse(
            anio=anio,
            mes=mes,
            total_horas_trabajadas=0.0,
            horas_convenio=147.3,
            balance_horas=0.0,
            dias_trabajados=0,
            horas_nocturnas=0.0,
            horas_festivas=0.0
        )
    
    # Calcular balance mensual
    # Obtener turnos del mes especificado
    from datetime import date
    import calendar
    
    # Primer y último día del mes
    primer_dia = date(anio, mes, 1)
    ultimo_dia_num = calendar.monthrange(anio, mes)[1]
    ultimo_dia = date(anio, mes, ultimo_dia_num)
    
    turnos = db.query(sql_models.Turno).filter(
        sql_models.Turno.empleado_id == empleado.id,
        sql_models.Turno.anio == anio,
        sql_models.Turno.mes == mes
    ).all()
    
    total_horas = 0
    horas_nocturnas = 0
    dias_trabajados = 0
    horas_festivas = 0
    
    for turno in turnos:
        total_horas += turno.horas_trabajadas
        horas_nocturnas += turno.horas_nocturnas
        horas_festivas += turno.horas_festivas
        if turno.horas_trabajadas > 0:
            dias_trabajados += 1
    
    horas_convenio_mes = 147.3  # Aproximado mensual
    balance = total_horas - horas_convenio_mes
    
    return BalanceMensualResponse(
        anio=anio,
        mes=mes,
        total_horas_trabajadas=total_horas,
        horas_convenio=horas_convenio_mes,
        balance_horas=balance,
        dias_trabajados=dias_trabajados,
        horas_nocturnas=horas_nocturnas,
        horas_festivas=horas_festivas
    )
