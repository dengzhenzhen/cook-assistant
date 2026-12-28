"""Shared source for the bundled preview and account-owned copies."""
from uuid import NAMESPACE_URL, uuid5

from cook_scheduler import Request, generate_plan
from .schemas import Recipe
from .scaling import scale_recipe

TEMPLATE = "dinner-v1"


def dishes():
    def dish(key, name, ingredients, steps, **kwargs):
        tasks = []
        for index, (action, seconds, tools, attention) in enumerate(steps):
            tasks.append(dict(id=f"{key}{index}", recipe_id=key, name=action,
                              duration_seconds=seconds, attention_type=attention,
                              resources={tool: 1 for tool in tools.split()},
                              dependencies=[tasks[-1]["id"]] if index else []))
        return Recipe(recipe_id=key, name=name, tasks=tasks,
                      ingredients=[dict(name=n, quantity=q, unit=u) for n, q, u in ingredients],
                      **kwargs)

    return [
        dish("s", "冬瓜海带汤", [("冬瓜", "300", "克"), ("泡发海带丝", "80", "克"),
                            ("水", "700", "毫升"), ("盐", "适量", "")], [
            ("冬瓜去皮切片，海带洗净", 180, "knife board", "active"),
            ("汤锅加水、冬瓜和海带，烧开转小火", 300, "", "active"),
            ("小火炖至冬瓜透明，留意水量", 720, "", "passive"),
            ("关火加盐，盛汤", 60, "", "active")],
            # The cook explicitly starts the simmer timer after switching to low heat.
            # Keep the burner and pot reserved during that interaction.
            holds=[dict(resource=r, start_task="s1", end_task="s3") for r in ("pot", "burner")]),
        dish("t", "番茄炒蛋", [("鸡蛋", "3", "个"), ("番茄", "2", "个"),
                           ("油", "15", "毫升"), ("盐", "适量", "")], [
            ("洗净番茄切块", 120, "knife board", "active"),
            ("打散鸡蛋", 60, "bowl", "active"),
            ("热油炒熟鸡蛋，盛出", 120, "wok burner", "active"),
            ("炒软番茄，加蛋和盐翻匀，盛出洗锅", 240, "wok burner", "active")],
            continuous_groups=[dict(task_ids=["t2", "t3"])]),
        dish("g", "清炒小白菜", [("小白菜", "300", "克"), ("油", "10", "毫升"), ("盐", "适量", "")], [
            ("小白菜洗净沥干，切段", 180, "knife board", "active"),
            ("热锅加油，炒熟小白菜，加盐盛出洗锅", 180, "wok burner", "active")]),
    ]


def for_account(user):
    def mapped(key):
        return str(uuid5(NAMESPACE_URL, f"kaifan/{user}/{TEMPLATE}/{key}"))

    for recipe in dishes():
        recipe.recipe_id = mapped(recipe.recipe_id)
        for task in recipe.tasks:
            task.recipe_id = recipe.recipe_id
            task.id = mapped(task.id)
            task.dependencies = list(map(mapped, task.dependencies))
        for hold in recipe.holds:
            hold.start_task = mapped(hold.start_task)
            if hold.end_task:
                hold.end_task = mapped(hold.end_task)
        for group in recipe.continuous_groups:
            group.task_ids = list(map(mapped, group.task_ids))
        yield Recipe.model_validate(recipe.model_dump())


def preview():
    recipes = dishes()
    request = Request(tasks=[t for r in recipes for t in r.tasks],
                      holds=[h for r in recipes for h in r.holds],
                      continuous_groups=[g for r in recipes for g in r.continuous_groups],
                      capacities=dict(burner=2, wok=1, pot=1, knife=1, board=1, bowl=1),
                      max_holding_seconds={r.recipe_id: r.max_holding_seconds for r in recipes})
    return dict(template=TEMPLATE, request=request.model_dump(),
                plan=generate_plan(request, time_limit_seconds=3).model_dump(),
                recipes={r.recipe_id: r.name for r in recipes},
                recipe_snapshots={r.recipe_id: scale_recipe(r, r.servings) for r in recipes})


if __name__ == "__main__":
    import json
    print(json.dumps(preview(), ensure_ascii=False, indent=2))
