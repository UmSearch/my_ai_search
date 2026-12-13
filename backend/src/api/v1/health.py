from fastapi import APIRouter, HTTPException, Request

health_router = APIRouter(prefix='/health')


@health_router.get('')
async def health_check(request: Request):
    """Liveness: процесс жив, даже если модели ещё грузятся."""
    models = getattr(request.app.state, 'models', {})
    return {'status': 'ok', 'models': models.get('status', 'loading'), 'stage': models.get('stage')}


@health_router.get('/ready')
async def ready_check(request: Request):
    """Readiness: 503, пока модели не загружены — для оркестраторов и LB."""
    models = getattr(request.app.state, 'models', {})
    if models.get('status') != 'ready':
        raise HTTPException(503, detail={'status': 'loading', 'stage': models.get('stage')})
    return {'status': 'ready'}
