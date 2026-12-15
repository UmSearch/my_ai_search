from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from src.api.dependencies import DBDep, UserDataDep
from src.schemas.users import UserRequestAdd, UserLogin
from src.models.enums import UserRole
from src.services.auth import AuthService
from src.exceptions import (
    SessionRevokedException,
    SessionRevokedHTTPException,
    RegistrationRoleDeniedException,
    RegistrationRoleDeniedHTTPException,
    UserEmailAlreadyExistsHTTPException,
    UserAlreadyExistsException,
    UserNotFoundException,
    UserNotFoundHTTPException,
    InvalidPasswordException,
    InvalidPasswordHTTPException,
)

auth_router = APIRouter(prefix="/auth", tags=["Авторизация и аутенфикация"])


def _is_local_request(request: Request) -> bool:
    local_hosts = {"localhost", "127.0.0.1"}
    origin = request.headers.get("origin")
    try:
        return request.url.hostname in local_hosts and (
            not origin or urlsplit(origin).hostname in local_hosts
        )
    except ValueError:
        return False


@auth_router.get("/registration-roles")
async def registration_roles(request: Request, response: Response) -> tuple[UserRole, ...]:
    response.headers["Cache-Control"] = "no-store"
    return AuthService.registration_roles(local_request=_is_local_request(request))


@auth_router.post("/register")
async def register_user(data: UserRequestAdd, db: DBDep, request: Request):
    try:
        await AuthService(db).register_user(data, local_request=_is_local_request(request))
    except RegistrationRoleDeniedException as error:
        raise RegistrationRoleDeniedHTTPException from error
    except UserAlreadyExistsException:
        raise UserEmailAlreadyExistsHTTPException
    return {"status": "OK"}


@auth_router.post("/login")
async def login_user(data: UserLogin, response: Response, db: DBDep):
    try:
        await AuthService(db).login_user(data, response)
    except UserNotFoundException:
        raise UserNotFoundHTTPException
    except SessionRevokedException as error:
        raise SessionRevokedHTTPException from error
    except InvalidPasswordException:
        raise InvalidPasswordHTTPException
    return {"status": "OK"}


@auth_router.get("/me")
async def get_me(user_data: UserDataDep, db: DBDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await AuthService(db).get_me(user_data.id)


@auth_router.delete("/logout")
async def logout_user(response: Response):
    await AuthService().logout_user(response)
    return {"status": "OK"}
