import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from service.app import app
from service.config import get_settings
from service.deepseek import parse_result
from service.schemas import Recipe


def recipe():
    return {
        'recipe_id': 'caramel', 'name': '焦糖',
        'tasks': [
            {'id': 'sugar', 'recipe_id': 'caramel', 'name': '加糖', 'duration_seconds': 30},
            {'id': 'stir', 'recipe_id': 'caramel', 'name': '搅拌', 'duration_seconds': 60},
        ],
        'continuous_groups': [{'task_ids': ['sugar', 'stir'], 'max_gap_seconds': 0}],
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('COOK_DATABASE_URL', f'sqlite+aiosqlite:///{tmp_path}/test.db')
    monkeypatch.setenv('COOK_ALLOW_DEVELOPMENT_LOGIN', 'true')
    get_settings.cache_clear()
    with TestClient(app) as instance:
        yield instance
    get_settings.cache_clear()


def test_saved_recipe_group_reaches_plan_request(client):
    assert client.post('/api/v1/recipes', json=recipe()).status_code == 201
    saved = client.get('/api/v1/recipes/caramel').json()
    assert saved['continuous_groups'] == recipe()['continuous_groups']
    kitchen = client.get('/api/v1/kitchens/default').json()
    response = client.post('/api/v1/plans/from-recipes', json={
        'recipe_ids': ['caramel'], 'kitchen_id': kitchen['kitchen_id'],
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['request']['continuous_groups'] == recipe()['continuous_groups']
    rows = {row['task_id']: row for row in result['plan']['tasks']}
    assert rows['stir']['start_seconds'] == rows['sugar']['end_seconds']


def test_recipe_rejects_unknown_group_task():
    data = recipe()
    data['continuous_groups'][0]['task_ids'][1] = 'missing'
    with pytest.raises(ValidationError):
        Recipe.model_validate(data)


def test_ai_import_remaps_group_task_ids():
    imported = parse_result(json.dumps(recipe(), ensure_ascii=False), 'text')
    assert imported.continuous_groups[0].task_ids == [task.id for task in imported.tasks]
    assert all(task.id.startswith(imported.recipe_id) for task in imported.tasks)
