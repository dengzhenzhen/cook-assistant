import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .config import get_settings
from .database import Base, KitchenRow, User, make_engine
from .imports import ImportWorker
from .local_provider import build_local_provider
from .rollout_monitor import RolloutStore
from .schemas import Kitchen


@asynccontextmanager
async def lifespan(app):
    settings=get_settings()
    if not 1 <= settings.local_max_queue <= 100:
        raise RuntimeError('本地解析队列上限无效。')
    if not settings.development_mode and len(settings.jwt_secret.get_secret_value()) < 32:
        raise RuntimeError('正式部署必须配置至少 32 字符的 COOK_JWT_SECRET。')
    if settings.rollout_database is not None and not settings.development_mode:
        raise RuntimeError('T21 LIVE 灰度尚未获准启用。')
    if settings.rollout_database is not None and settings.ai_provider == 'local':
        raise RuntimeError('T21 shadow 对照必须与候选本地 provider 独立。')
    if (settings.rollout_database is not None and
            settings.deepseek_api_key.get_secret_value()):
        raise RuntimeError('T21 SIMULATED 灰度不能连接付费云端。')
    engine=make_engine(settings.database_url)
    async with AsyncExitStack() as resources:
        resources.push_async_callback(engine.dispose)
        sessions=async_sessionmaker(engine,expire_on_commit=False)
        app.state.settings=settings;app.state.sessions=sessions
        # Serialize cache lookup + quota reservation + insert in the single-process
        # importer, including double-taps and concurrent menu resolution requests.
        app.state.import_enqueue_lock = asyncio.Lock()
        if settings.development_mode:
            async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
            async with sessions() as db:
                if await db.get(User,'local-developer') is None:
                    db.add(User(id='local-developer',name='本地开发账号'));await db.flush()
                if await db.scalar(select(KitchenRow).where(KitchenRow.user_id=='local-developer')) is None:
                    kitchen=Kitchen();db.add(KitchenRow(id=kitchen.kitchen_id,user_id='local-developer',document=kitchen.model_dump()))
                await db.commit()
        worker=ImportWorker(sessions,settings)
        app.state.rollout_monitor = (RolloutStore(settings.rollout_database)
                                     if settings.rollout_database is not None else None)
        if app.state.rollout_monitor is not None:
            resources.callback(app.state.rollout_monitor.close)
            if app.state.rollout_monitor._state()['scope'] != 'SIMULATED':
                raise RuntimeError('T21 rollout scope 不允许真实流量。')
        app.state.local_provider = (await build_local_provider(settings)
                                    if settings.ai_provider == 'local' or
                                    app.state.rollout_monitor is not None else None)
        if app.state.local_provider is not None:
            resources.push_async_callback(app.state.local_provider.close)
        if (app.state.rollout_monitor is not None and
                app.state.local_provider.release.get('release_sha256') !=
                app.state.rollout_monitor._state()['release_sha']):
            raise RuntimeError('T21 rollout 候选发布与已验证本地 provider 不一致。')
        worker.local_provider = app.state.local_provider
        worker.rollout_monitor = app.state.rollout_monitor
        app.state.import_worker=worker
        await worker.restore()
        count=settings.local_max_concurrency if settings.ai_provider == 'local' else 1
        tasks=[asyncio.create_task(worker.run()) for _ in range(count)]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for task in list(worker.shadow_tasks):
                task.cancel()
            await asyncio.gather(*worker.shadow_tasks, return_exceptions=True)
