import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text

app = FastAPI(title="美食探店平台")
db = create_engine(os.getenv("FOOD_DATABASE_URL", "sqlite:///food.db"))
categories = ["家常菜", "小吃", "甜点", "饮品"]

with db.begin() as connection:
    for statement in (
        "CREATE TABLE IF NOT EXISTS recipes (id VARCHAR(36) PRIMARY KEY, title VARCHAR(100) NOT NULL, category VARCHAR(30) NOT NULL, author VARCHAR(60) NOT NULL, content TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS comments (id VARCHAR(36) PRIMARY KEY, recipe_id VARCHAR(36) NOT NULL, author VARCHAR(60) NOT NULL, content TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS favorites (recipe_id VARCHAR(36) NOT NULL, author VARCHAR(60) NOT NULL, PRIMARY KEY (recipe_id, author))",
        "CREATE TABLE IF NOT EXISTS notices (id VARCHAR(36) PRIMARY KEY, content TEXT NOT NULL)",
    ):
        connection.execute(text(statement))


def query(sql, **params):
    with db.connect() as connection:
        return list(connection.execute(text(sql), params).mappings().all())


def write(sql, **params):
    with db.begin() as connection:
        connection.execute(text(sql), params)


def require_recipe(recipe_id):
    if not query("SELECT id FROM recipes WHERE id=:id", id=recipe_id):
        raise HTTPException(404, "菜谱不存在")


def admin(key):
    if not os.getenv("FOOD_ADMIN_KEY") or key != os.getenv("FOOD_ADMIN_KEY"):
        raise HTTPException(403, "后台口令错误或未配置")


class Message(BaseModel):
    author: str = Field(min_length=1, max_length=60)
    content: str = Field(min_length=1, max_length=5000)


class Recipe(Message):
    title: str = Field(min_length=1, max_length=100)
    category: str


class Notice(BaseModel):
    key: str
    content: str = Field(min_length=1, max_length=3000)


@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/api/recipes")
def recipes(category: str = "", author: str = "", favorite: str = ""):
    return query(
        """SELECT r.* FROM recipes r
           WHERE (:category='' OR r.category=:category)
             AND (:author='' OR r.author=:author)
             AND (:favorite='' OR EXISTS
               (SELECT 1 FROM favorites f WHERE f.recipe_id=r.id AND f.author=:favorite))
           ORDER BY r.title, r.id""",
        category=category, author=author, favorite=favorite,
    )


@app.post("/api/recipes", status_code=201)
def publish(recipe: Recipe):
    from uuid import uuid4
    if recipe.category not in categories:
        raise HTTPException(422, "无效分类")
    identifier = str(uuid4())
    write("INSERT INTO recipes VALUES (:id,:title,:category,:author,:content)",
          id=identifier, **recipe.model_dump())
    return {"id": identifier}


@app.get("/api/recipes/{recipe_id}/comments")
def comments(recipe_id: str):
    require_recipe(recipe_id)
    return query("SELECT * FROM comments WHERE recipe_id=:id ORDER BY id", id=recipe_id)


@app.post("/api/recipes/{recipe_id}/comments", status_code=201)
def comment(recipe_id: str, message: Message):
    from uuid import uuid4
    require_recipe(recipe_id)
    write("INSERT INTO comments VALUES (:id,:recipe_id,:author,:content)",
          id=str(uuid4()), recipe_id=recipe_id, **message.model_dump())
    return {"ok": True}


@app.put("/api/recipes/{recipe_id}/favorite")
def favorite_recipe(recipe_id: str, author: str, saved: bool):
    from sqlalchemy.exc import IntegrityError
    require_recipe(recipe_id)
    if not author.strip() or len(author) > 60:
        raise HTTPException(422, "请输入昵称")
    if saved:
        try:
            write("INSERT INTO favorites VALUES (:id,:author)", id=recipe_id, author=author)
        except IntegrityError:
            pass
    else:
        write("DELETE FROM favorites WHERE recipe_id=:id AND author=:author", id=recipe_id, author=author)
    return {"saved": saved}


@app.get("/api/notices")
def notices():
    return query("SELECT content FROM notices ORDER BY id")


@app.post("/api/notices", status_code=201)
def post_notice(notice: Notice):
    from uuid import uuid4
    admin(notice.key)
    write("INSERT INTO notices VALUES (:id,:content)", id=str(uuid4()), content=notice.content)
    return {"ok": True}


@app.get("/api/dashboard")
def dashboard(key: str):
    admin(key)
    return {
        "菜谱": query("SELECT COUNT(*) AS total FROM recipes")[0]["total"],
        "评论": query("SELECT COUNT(*) AS total FROM comments")[0]["total"],
        "收藏": query("SELECT COUNT(*) AS total FROM favorites")[0]["total"],
        "公告": query("SELECT COUNT(*) AS total FROM notices")[0]["total"],
    }


@app.get("/api/expert")
def expert(question: str):
    matches = [category for category in categories if category in question]
    choices = recipes(category=matches[0]) if matches else recipes()
    matching_titles = [item for item in choices if item["title"] in question]
    recommendations = (matching_titles or choices)[:3]
    return {
        "answer": "试试：" + "、".join(item["title"] for item in recommendations)
        if recommendations else "当前分类还没有菜谱，可以试试其他分类。",
    }
