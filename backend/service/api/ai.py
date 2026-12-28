import base64
import hashlib
import io
import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..database import AIQuota, AIUsage, ImportJob, RecipeRow
from ..deepseek import normalize_resources
from ..imports import reserve_quotas
from ..rollout_monitor import recipe_digest, recipe_field_digests
from ..schemas import Recipe, TextImport, new_id
from .catalog import DB, Owner, owned

router=APIRouter(prefix='/api/v1')


class CorrectionCandidateRequest(BaseModel):
    job_id: str = Field(min_length=1, max_length=80)
    prior_recipe_sha256: str = Field(min_length=64, max_length=64)
    changed_fields: list[str] = Field(min_length=1, max_length=10)


def job_view(job):
    recipe=Recipe.model_validate(job.result) if job.result else None
    if recipe and job.payload.get('parser_version')!=2:
        recipe=normalize_resources(recipe)
    result=recipe.model_dump() if recipe else None
    return {'job_id':job.id,'status':job.status,'recipe':result,'error':job.error,
            'error_code':job.payload.get('error_code'),
            'result_status':job.payload.get('result_status'),
            'fallback_reason':job.payload.get('fallback_reason'),
            'used_sources':job.payload.get('used_sources',[])}


async def enqueue(request,db,user,payload):
    async with request.app.state.import_enqueue_lock:
        return await _enqueue(request, db, user, payload)


async def _enqueue(request,db,user,payload):
    settings=request.app.state.settings
    local=request.app.state.local_provider
    rollout=request.app.state.rollout_monitor
    fingerprint=({'provider':'local','release':local.release['release_sha256'],
                  'route':local.release['route'],'index':local.release['evidence'][
                      't13_index_manifest']['sha256'],'schema':'1.0',
                  'cloud_fallback':settings.cloud_fallback_enabled}
                 if settings.ai_provider=='local' and local is not None else
                 {'provider':'deepseek','model':settings.deepseek_model,'schema':'legacy-v2'})
    if rollout is not None:
        state=rollout._state()
        fingerprint['rollout']={'release':state['release_sha'],'phase':state['phase'],
                                'generation':state['generation']}
    digest=hashlib.sha256(json.dumps({'configuration':fingerprint,'payload':payload},
                                   sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    cached=await db.scalar(select(ImportJob).where(ImportJob.user_id==user,ImportJob.digest==digest,
        ImportJob.status.in_(['pending','running','completed'])).order_by(ImportJob.created_at.desc()))
    if cached: return job_view(cached)
    if settings.ai_provider=='deepseek' and not settings.deepseek_api_key.get_secret_value():
        raise HTTPException(503,'尚未配置 DeepSeek API。')
    if settings.ai_provider=='local':
        if local is None: raise HTTPException(503,'本地推理尚未通过部署配置。')
    if settings.ai_provider=='local' or rollout is not None:
        if request.app.state.import_worker.queue.qsize()>=settings.local_max_queue:
            raise HTTPException(503,'本地解析队列已满，请稍后重试。')
    await reserve_quotas(db,user,settings)
    job_id=new_id()
    if rollout is not None:
        source_hash=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        principal_hash=hashlib.sha256((state['release_sha']+user).encode()).hexdigest()
        source_class=('image' if payload.get('source')=='image' else 'name_only'
                      if payload.get('mode')=='retrieve_by_name' else 'full_text')
        try:
            assignment=rollout.assign(request_id=job_id,principal_hash=principal_hash,
                                      source_hash=source_hash,mode=payload.get('mode','extract_text'),
                                      source_class=source_class)
        except ValueError as error:
            raise HTTPException(503,'灰度已停止，请稍后重试。') from error
        payload={**payload,'_rollout_assignment':assignment}
    job=ImportJob(id=job_id,user_id=user,digest=digest,payload=payload,status='pending')
    db.add(job);await db.commit()
    request.app.state.import_worker.queue.put_nowait(job.id)
    return job_view(job)


@router.get('/ai/status')
async def status(request:Request,db:DB,user:Owner):
    settings=request.app.state.settings
    day=datetime.now(timezone.utc).strftime('%Y%m%d')
    quota=await db.get(AIQuota,f'{user}:day:{day}')
    tokens=await db.execute(select(func.sum(AIUsage.input_tokens),func.sum(AIUsage.output_tokens))
        .join(ImportJob,AIUsage.job_id==ImportJob.id).where(ImportJob.user_id==user))
    input_tokens,output_tokens=tokens.one()
    local=request.app.state.local_provider
    return {'provider':'Local' if settings.ai_provider=='local' else 'DeepSeek',
        'configured':local is not None if settings.ai_provider=='local' else
                     bool(settings.deepseek_api_key.get_secret_value()),
        'model':local.release['evidence']['model_gguf']['sha256'] if local else settings.deepseek_model,
        'daily_used':quota.count if quota else 0,'daily_limit':settings.ai_daily_limit,
        'input_tokens':input_tokens or 0,'output_tokens':output_tokens or 0}


@router.post('/recipes/import/text',status_code=202)
async def import_text(payload:TextImport,request:Request,db:DB,user:Owner):
    text=payload.text.strip()
    if not text: raise HTTPException(422,'请输入菜名或菜谱内容。')
    if payload.mode=='retrieve_by_name' and len(text)>80:
        raise HTTPException(422,'菜名最多 80 个字符。')
    return await enqueue(request,db,user,{'source':'text','text':text,'mode':payload.mode})


@router.post('/recipes/import/image',status_code=202)
async def import_images(images:list[UploadFile],request:Request,db:DB,user:Owner):
    from PIL import Image, UnidentifiedImageError
    settings=request.app.state.settings
    if settings.ai_provider=='local' and not (settings.cloud_fallback_enabled and
                                               settings.deepseek_api_key.get_secret_value()):
        raise HTTPException(422,'本地文本模型不支持图片，请输入菜谱文字。')
    if not 1<=len(images)<=5: raise HTTPException(422,'每次请选择 1–5 张图片。')
    urls=[]
    for upload in images:
        content=await upload.read(4*1024*1024+1)
        if len(content)>4*1024*1024: raise HTTPException(413,'单张图片不能超过 4MB。')
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format not in ('JPEG','PNG','WEBP') or max(image.size)>4096:
                    raise HTTPException(422,'支持 JPEG/PNG/WebP 图片，单边最多 4096 像素。')
                mime=Image.MIME[image.format];image.verify()
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError) as exc:
            raise HTTPException(422,'图片内容无效。') from exc
        urls.append('data:'+mime+';base64,'+base64.b64encode(content).decode())
    return await enqueue(request,db,user,{'source':'image','text':'解析这些截图中同一道菜的完整菜谱。','images':urls})


@router.get('/import-jobs/{job_id}')
async def import_job(job_id:str,db:DB,user:Owner):
    job = await owned(db, ImportJob, job_id, user)
    if job.payload.get('kind') == 'recommendation':
        raise HTTPException(404, '菜谱导入任务不存在。')
    return job_view(job)


@router.post('/recipes/{recipe_id}/correction-candidates', status_code=202)
async def correction_candidate(recipe_id: str, payload: CorrectionCandidateRequest,
                               request: Request, db: DB, user: Owner):
    rollout = request.app.state.rollout_monitor
    if rollout is None:
        raise HTTPException(503, '纠错候选收集未启用。')
    job = await owned(db, ImportJob, payload.job_id, user)
    row = await owned(db, RecipeRow, recipe_id, user)
    if (job.status != 'completed' or job.result is None or
            job.result.get('recipe_id') != recipe_id):
        raise HTTPException(422, '纠错与原导入任务或菜谱不一致。')
    current = Recipe.model_validate(row.document)
    original = Recipe.model_validate(job.result)
    draft_sha = recipe_digest(original.model_dump(mode='json'))
    if payload.prior_recipe_sha256 == draft_sha:
        first_changes = {field for field in type(original).model_fields
                         if getattr(original, field) != getattr(current, field)}
        if set(payload.changed_fields) != first_changes:
            raise HTTPException(422, '纠错字段与已保存菜谱差异不一致。')
    try:
        candidate = rollout.submit_correction(
            request_id=job.id, recipe_id=recipe_id,
            original_sha256=payload.prior_recipe_sha256,
            corrected_sha256=recipe_digest(current.model_dump(mode='json')),
            changed_fields=payload.changed_fields,
            field_digests=recipe_field_digests(current.model_dump(mode='json')))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {'candidate_id': candidate['candidate_id'],
            'review_status': candidate['review_status'],
            'training_eligible': False, 'release_sha': candidate['release_sha']}
