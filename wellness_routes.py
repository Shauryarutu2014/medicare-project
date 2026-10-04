"""Flask routes for the authenticated wellness education section."""

import re

from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import or_

from wellness_data import HERBS, PANCHAKARMA_MYTHS, PANCHAKARMA_PROCEDURES


WELLNESS_DISCLAIMER = (
    "Medicare Health Web provides general health education and awareness. Ayurveda and "
    "Panchakarma information describes traditional concepts and should not be considered a "
    "diagnosis, prescription, or substitute for professional medical advice. Consult an "
    "appropriately qualified healthcare or Ayurvedic professional before starting treatment, "
    "using medicinal products, making major dietary changes, or undergoing any therapeutic procedure."
)
PANCHA_SAFETY = "Do not attempt Panchakarma procedures at home based on this website."
QUIZ_CATEGORIES = (
    "Ayurveda", "Panchakarma", "Healthy Diet", "Yoga", "General Health Awareness"
)


def register_wellness_routes(
    app, db, WellnessCategory, WellnessArticle, WellnessQuizQuestion,
    login_required, admin_panel_login_required,
):
    """Register wellness pages and admin-only content management on the existing app."""

    @app.context_processor
    def wellness_template_context():
        return {
            "wellness_disclaimer": WELLNESS_DISCLAIMER,
            "panchakarma_safety": PANCHA_SAFETY,
        }

    @app.route("/wellness")
    @login_required
    def wellness_dashboard():
        categories = WellnessCategory.query.order_by(WellnessCategory.name).all()
        article_count = WellnessArticle.query.count()
        return render_template(
            "wellness_dashboard.html", categories=categories, article_count=article_count
        )

    @app.route("/wellness/ayurveda")
    @login_required
    def wellness_ayurveda():
        return render_template(
            "wellness_ayurveda.html", herbs=HERBS
        )

    @app.route("/wellness/panchakarma")
    @login_required
    def wellness_panchakarma():
        return render_template(
            "wellness_panchakarma.html",
            procedures=PANCHAKARMA_PROCEDURES,
            myths=PANCHAKARMA_MYTHS,
        )

    @app.route("/wellness/diet")
    @login_required
    def wellness_diet():
        return render_template("wellness_diet.html")

    @app.route("/wellness/yoga")
    @login_required
    def wellness_yoga():
        return render_template("wellness_yoga.html")

    @app.route("/wellness/quiz")
    @login_required
    def wellness_quiz():
        category = request.args.get("category", "Ayurveda")
        if category not in QUIZ_CATEGORIES:
            category = "Ayurveda"
        questions = WellnessQuizQuestion.query.filter_by(
            quiz_category=category, is_active=True
        ).order_by(WellnessQuizQuestion.id).all()
        payload = [
            {
                "question": item.question,
                "options": item.options,
                "correct_index": item.correct_index,
                "explanation": item.explanation,
            }
            for item in questions
        ]
        return render_template(
            "wellness_quiz.html",
            quiz_categories=QUIZ_CATEGORIES,
            quiz_category=category,
            questions=payload,
        )

    @app.route("/wellness/education")
    @login_required
    def wellness_education():
        search = request.args.get("q", "").strip()[:100]
        selected_slug = request.args.get("category", "").strip()[:90]
        query = WellnessArticle.query.join(WellnessCategory)
        if selected_slug:
            query = query.filter(WellnessCategory.slug == selected_slug)
        if search:
            pattern = f"%{search}%"
            query = query.filter(or_(
                WellnessArticle.title.ilike(pattern),
                WellnessArticle.summary.ilike(pattern),
                WellnessArticle.body.ilike(pattern),
                WellnessCategory.name.ilike(pattern),
            ))
        articles = query.order_by(WellnessArticle.updated_at.desc()).all()
        categories = WellnessCategory.query.order_by(WellnessCategory.name).all()
        return render_template(
            "wellness_education.html",
            articles=articles,
            categories=categories,
            search=search,
            selected_slug=selected_slug,
        )

    @app.route("/wellness/education/<int:article_id>")
    @login_required
    def wellness_article(article_id):
        article = WellnessArticle.query.get_or_404(article_id)
        return render_template(
            "wellness_article.html", article=article
        )

    @app.route("/wellness/search")
    @login_required
    def wellness_search():
        term = request.args.get("q", "").strip()[:100]
        results = []
        if term:
            haystack = term.casefold()
            pages = [
                ("🌿 Ayurveda", "Explore traditional Ayurvedic concepts, daily routine, and herb awareness.", "wellness_ayurveda", "ayurveda vata pitta kapha dosha herb herbs dinacharya"),
                ("🧘 Panchakarma", "Read high-level awareness information about traditional supervised practices.", "wellness_panchakarma", "panchakarma vamana virechana basti nasya raktamokshana detox"),
                ("🥗 Healthy Diet Plan", "Explore balanced plates, flexible Indian meal ideas, and food groups.", "wellness_diet", "diet nutrition food meals hydration vegetables grains protein"),
                ("🧘 Yoga & Lifestyle", "Explore everyday movement awareness and the existing Medicare yoga library.", "wellness_yoga", "yoga movement physical activity lifestyle"),
                ("🧠 Health Awareness Quiz", "Try an educational quiz on wellness topics.", "wellness_quiz", "quiz awareness health knowledge"),
                ("📚 Wellness Education", "Browse the searchable wellness education library.", "wellness_education", "education article articles sleep mental wellbeing hydration"),
            ]
            for title, summary, endpoint, keywords in pages:
                if haystack in f"{title} {summary} {keywords}".casefold():
                    results.append({"title": title, "summary": summary, "href": url_for(endpoint)})
            matching_herbs = [
                herb["name"] for herb in HERBS
                if haystack in " ".join((
                    herb["name"], herb["description"], herb["traditional"],
                    herb["forms"], herb["safety"],
                )).casefold()
            ]
            if matching_herbs:
                results.append({
                    "title": "🌿 Ayurveda — Herb information",
                    "summary": f"Herb information matches: {', '.join(matching_herbs)}. Read traditional context and general safety awareness.",
                    "href": f"{url_for('wellness_ayurveda')}#herb-library",
                })
            pattern = f"%{term}%"
            matching_articles = WellnessArticle.query.join(WellnessCategory).filter(or_(
                WellnessArticle.title.ilike(pattern),
                WellnessArticle.summary.ilike(pattern),
                WellnessArticle.body.ilike(pattern),
                WellnessCategory.name.ilike(pattern),
            )).order_by(WellnessArticle.updated_at.desc()).limit(30).all()
            known = {item["href"] for item in results}
            for article in matching_articles:
                href = url_for("wellness_article", article_id=article.id)
                if href not in known:
                    results.append({
                        "title": f"{article.wellness_category.icon} {article.title}",
                        "summary": article.summary,
                        "href": href,
                    })
                    known.add(href)
        return render_template("wellness_search.html", term=term, results=results)

    @app.route("/admin/wellness")
    @admin_panel_login_required
    def admin_wellness():
        categories = WellnessCategory.query.order_by(WellnessCategory.name).all()
        articles = WellnessArticle.query.join(WellnessCategory).order_by(
            WellnessArticle.updated_at.desc()
        ).all()
        questions = WellnessQuizQuestion.query.order_by(
            WellnessQuizQuestion.quiz_category, WellnessQuizQuestion.id
        ).all()
        return render_template(
            "admin/wellness.html",
            categories=categories,
            articles=articles,
            questions=questions,
            quiz_categories=QUIZ_CATEGORIES,
        )

    def render_article_form(article, status=200):
        categories = WellnessCategory.query.order_by(WellnessCategory.name).all()
        return render_template(
            "admin/wellness_article_form.html",
            article=article,
            categories=categories,
        ), status

    @app.route("/admin/wellness/articles/new", methods=["GET", "POST"])
    @admin_panel_login_required
    def admin_wellness_article_new():
        article = None
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            summary = request.form.get("summary", "").strip()
            body = request.form.get("body", "").strip()
            category = db.session.get(WellnessCategory, request.form.get("category_id", type=int))
            if not category or not (3 <= len(title) <= 180) or not summary or len(summary) > 360 or not body or len(body) > 10000:
                flash("Enter a title, summary, article text, and valid category within the field limits.", "error")
                return render_article_form(None, 400)
            try:
                article = WellnessArticle(
                    category_id=category.id, title=title, summary=summary, body=body
                )
                db.session.add(article)
                db.session.commit()
                flash("Wellness article added.", "success")
                return redirect(url_for("admin_wellness"))
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to add wellness article")
                flash("The article could not be saved. Please try again.", "error")
                return render_article_form(None, 500)
        return render_article_form(article)

    @app.route("/admin/wellness/articles/<int:article_id>/edit", methods=["GET", "POST"])
    @admin_panel_login_required
    def admin_wellness_article_edit(article_id):
        article = WellnessArticle.query.get_or_404(article_id)
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            summary = request.form.get("summary", "").strip()
            body = request.form.get("body", "").strip()
            category = db.session.get(WellnessCategory, request.form.get("category_id", type=int))
            if not category or not (3 <= len(title) <= 180) or not summary or len(summary) > 360 or not body or len(body) > 10000:
                flash("Enter a title, summary, article text, and valid category within the field limits.", "error")
                return render_article_form(article, 400)
            try:
                article.category_id = category.id
                article.title, article.summary, article.body = title, summary, body
                db.session.commit()
                flash("Wellness article updated.", "success")
                return redirect(url_for("admin_wellness"))
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to update wellness article")
                flash("The article could not be updated. Please try again.", "error")
                return render_article_form(article, 500)
        return render_article_form(article)

    @app.route("/admin/wellness/articles/<int:article_id>/delete", methods=["POST"])
    @admin_panel_login_required
    def admin_wellness_article_delete(article_id):
        article = WellnessArticle.query.get_or_404(article_id)
        try:
            db.session.delete(article)
            db.session.commit()
            flash("Wellness article deleted.", "success")
        except Exception:
            db.session.rollback()
            app.logger.exception("Unable to delete wellness article")
            flash("The article could not be deleted. Please try again.", "error")
        return redirect(url_for("admin_wellness"))

    def render_question_form(question, status=200):
        return render_template(
            "admin/wellness_question_form.html",
            question=question,
            quiz_categories=QUIZ_CATEGORIES,
        ), status

    @app.route("/admin/wellness/questions/new", methods=["GET", "POST"])
    @admin_panel_login_required
    def admin_wellness_question_new():
        if request.method == "POST":
            values = _question_values(request)
            if values is None:
                flash("Provide a valid quiz category, question, four options, correct answer, and explanation.", "error")
                return render_question_form(None, 400)
            if WellnessQuizQuestion.query.filter_by(
                quiz_category=values["quiz_category"], is_active=True
            ).count() >= 15:
                flash("Each quiz can have at most 15 active questions.", "warning")
                return render_question_form(None, 400)
            try:
                db.session.add(WellnessQuizQuestion(**values))
                db.session.commit()
                flash("Quiz question added.", "success")
                return redirect(url_for("admin_wellness"))
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to add wellness quiz question")
                flash("The quiz question could not be saved.", "error")
                return render_question_form(None, 500)
        return render_question_form(None)

    @app.route("/admin/wellness/questions/<int:question_id>/edit", methods=["GET", "POST"])
    @admin_panel_login_required
    def admin_wellness_question_edit(question_id):
        question = WellnessQuizQuestion.query.get_or_404(question_id)
        if request.method == "POST":
            values = _question_values(request)
            if values is None:
                flash("Provide a valid quiz category, question, four options, correct answer, and explanation.", "error")
                return render_question_form(question, 400)
            if (
                values["quiz_category"] != question.quiz_category
                and WellnessQuizQuestion.query.filter_by(
                    quiz_category=question.quiz_category, is_active=True
                ).count() <= 10
            ):
                flash("Each quiz needs at least 10 active questions. Add a replacement before moving this one.", "warning")
                return render_question_form(question, 400)
            if (
                values["quiz_category"] != question.quiz_category
                and WellnessQuizQuestion.query.filter_by(
                    quiz_category=values["quiz_category"], is_active=True
                ).count() >= 15
            ):
                flash("Each quiz can have at most 15 active questions.", "warning")
                return render_question_form(question, 400)
            try:
                for field, value in values.items():
                    setattr(question, field, value)
                db.session.commit()
                flash("Quiz question updated.", "success")
                return redirect(url_for("admin_wellness"))
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to update wellness quiz question")
                flash("The quiz question could not be updated.", "error")
                return render_question_form(question, 500)
        return render_question_form(question)

    @app.route("/admin/wellness/questions/<int:question_id>/delete", methods=["POST"])
    @admin_panel_login_required
    def admin_wellness_question_delete(question_id):
        question = WellnessQuizQuestion.query.get_or_404(question_id)
        if WellnessQuizQuestion.query.filter_by(
            quiz_category=question.quiz_category, is_active=True
        ).count() <= 10:
            flash("Each quiz must keep at least 10 active questions. Add a replacement before deleting this one.", "warning")
            return redirect(url_for("admin_wellness"))
        try:
            db.session.delete(question)
            db.session.commit()
            flash("Quiz question deleted.", "success")
        except Exception:
            db.session.rollback()
            app.logger.exception("Unable to delete wellness quiz question")
            flash("The quiz question could not be deleted.", "error")
        return redirect(url_for("admin_wellness"))

    def _question_values(form_request):
        form = form_request.form
        category = form.get("quiz_category", "").strip()
        question_text = form.get("question", "").strip()
        options = [form.get(f"option_{i}", "").strip() for i in range(4)]
        correct_index = form_request.form.get("correct_index", type=int)
        explanation = form.get("explanation", "").strip()
        if (
            category not in QUIZ_CATEGORIES or not question_text or len(question_text) > 500
            or any(not option or len(option) > 180 for option in options)
            or correct_index not in range(4) or not explanation or len(explanation) > 700
        ):
            return None
        return {
            "quiz_category": category,
            "question": question_text,
            "options": options,
            "correct_index": correct_index,
            "explanation": explanation,
            "is_active": True,
        }

    @app.route("/admin/wellness/categories", methods=["POST"])
    @admin_panel_login_required
    def admin_wellness_category_new():
        name = request.form.get("name", "").strip()
        icon = request.form.get("icon", "📚").strip()[:12] or "📚"
        slug = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")
        if not (2 <= len(name) <= 80) or not slug or len(slug) > 90:
            flash("Enter a category name between 2 and 80 characters.", "error")
        elif WellnessCategory.query.filter(
            or_(WellnessCategory.name.ilike(name), WellnessCategory.slug == slug)
        ).first():
            flash("A category with that name already exists.", "error")
        else:
            try:
                db.session.add(WellnessCategory(name=name, slug=slug, icon=icon))
                db.session.commit()
                flash("Wellness category added.", "success")
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to add wellness category")
                flash("The category could not be saved.", "error")
        return redirect(url_for("admin_wellness"))

    @app.route("/admin/wellness/categories/<int:category_id>/edit", methods=["POST"])
    @admin_panel_login_required
    def admin_wellness_category_edit(category_id):
        category = WellnessCategory.query.get_or_404(category_id)
        name = request.form.get("name", "").strip()
        icon = request.form.get("icon", "📚").strip()[:12] or "📚"
        if not (2 <= len(name) <= 80):
            flash("Enter a category name between 2 and 80 characters.", "error")
        elif WellnessCategory.query.filter(
            WellnessCategory.id != category.id, WellnessCategory.name.ilike(name)
        ).first():
            flash("A category with that name already exists.", "error")
        else:
            try:
                category.name, category.icon = name, icon
                db.session.commit()
                flash("Wellness category updated.", "success")
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to update wellness category")
                flash("The category could not be updated.", "error")
        return redirect(url_for("admin_wellness"))

    @app.route("/admin/wellness/categories/<int:category_id>/delete", methods=["POST"])
    @admin_panel_login_required
    def admin_wellness_category_delete(category_id):
        category = WellnessCategory.query.get_or_404(category_id)
        if category.articles:
            flash("Move or delete this category's articles before removing the category.", "warning")
        else:
            try:
                db.session.delete(category)
                db.session.commit()
                flash("Wellness category deleted.", "success")
            except Exception:
                db.session.rollback()
                app.logger.exception("Unable to delete wellness category")
                flash("The category could not be deleted.", "error")
        return redirect(url_for("admin_wellness"))