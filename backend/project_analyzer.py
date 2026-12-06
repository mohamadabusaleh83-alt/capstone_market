"""
AI Project Analyzer — Phase 2
Capstone Market: طبقة عزل كاملة للذكاء الاصطناعي.
لا تعتمد على ai_matcher.py إلا لتوحيد المهارات (read-only).
"""
import os
import json
import re
import logging
from typing import Optional, Tuple
from datetime import datetime, timezone

import httpx  # مُعرّف صراحة في backend/requirements.txt

from ai_matcher import (  # Phase 1 reuse — read-only
    canonicalize_skill,
    parse_skills_list,
    NORMALIZED_CANONICAL_SKILLS_MAP,
    DISPLAY_NAMES,
    normalize_text
)

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"
GEMINI_MODEL_ID = os.getenv("GEMINI_MODEL_ID", GEMINI_DEFAULT_MODEL)

# ==========================================
# تعليمات النظام — Arabic-first & Concise Technical Keywords
# ==========================================

SYSTEM_PROMPT_AR = """
أنت خبير ومحلل معماري برمجيات متخصص في مشاريع التخرج الجامعية والربط الأكاديمي الصناعي.
سيصف لك شريك صناعي (شركة) مشكلة عمل أو فكرة تقنية بلغة طبيعية (عامية أو فصحى).

مهمتك:
1. استخراج الكلمات المفتاحية التقنية المحددة والموجزة فقط (Technical Keywords) اللازمة لإنجاز المشروع (مثل: React, FastAPI, PostgreSQL, Flutter, UI/UX, Docker, Machine Learning, TailwindCSS).
   - تحذير صارم: لا تضع جملاً أو عبارات وصفية كاسم مهارة. المهارة يجب أن تكون اسماً تقنياً معيارياً وموجزاً (1-3 كلمات كحد أقصى).
2. صياغة ملخص تقني احترافي ودقيق للمشروع (Technical Summary) يشرح الهدف المعماري وحل المشكلة بلغة أكاديمية رصينة (بالعربية وبالإنجليزية).
3. تقييم مستوى تعقيد المشروع (complexity_level: simple, medium, complex, advanced) وشرح أسباب هذا التقييم.
4. تحديد المخرجات والنتائج المتوقعة من فريق الطلاب (expected_deliverables).
5. تقديم تفسير علمي لكل مهارة تم اقتراحها ولماذا هي مطلوبة في المشروع (skill_explanations).
6. اقتراح عدد الطلاب المثالي لفريق المشروع (suggested_seat_range: مثلاً '3-4 طلاب').
7. إرجاع النتائج حصراً بترميز JSON متوافق مع المخطط (Schema) المحدد.
"""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "suggested_skills": {"type": "ARRAY", "items": {"type": "STRING"}},
        "suggested_category": {"type": "STRING"},
        "complexity_level": {
            "type": "STRING",
            "enum": ["simple", "medium", "complex", "advanced"]
        },
        "complexity_explanation_ar": {"type": "STRING"},
        "complexity_explanation_en": {"type": "STRING"},
        "expected_deliverables": {"type": "ARRAY", "items": {"type": "STRING"}},
        "technical_summary_ar": {"type": "STRING"},
        "technical_summary_en": {"type": "STRING"},
        "skill_explanations": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "skill": {"type": "STRING"},
                    "reason_ar": {"type": "STRING"},
                    "reason_en": {"type": "STRING"}
                },
                "required": ["skill", "reason_ar", "reason_en"]
            }
        },
        "suggested_seat_range": {"type": "STRING"},
        "analysis_confidence": {"type": "NUMBER"}
    },
    "required": [
        "suggested_skills", "complexity_level",
        "complexity_explanation_ar", "complexity_explanation_en",
        "expected_deliverables", "technical_summary_ar", "technical_summary_en",
        "skill_explanations", "suggested_seat_range", "analysis_confidence"
    ]
}


class GeminiAdapter:
    """AIProviderAdapter — Gemini Flash عبر REST مع مصادقة الهيدر الآمنة (x-goog-api-key)"""

    def __init__(self, api_key: str, model_id: Optional[str] = None):
        self.api_key = api_key
        self.model_id = model_id or os.getenv("GEMINI_MODEL_ID", GEMINI_DEFAULT_MODEL)
        self.url = f"{GEMINI_API_BASE}/{self.model_id}:generateContent"

    def generate(self, prompt: str) -> dict:
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": RESPONSE_SCHEMA,
                "temperature": 0.2,
                "maxOutputTokens": 2048
            },
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT_AR}]}
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key
        }
        with httpx.Client(timeout=12.0) as client:
            resp = client.post(self.url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(raw_text)


class LocalFallbackAdapter:
    """
    تحليل محلي ذكي احتياطي — يعمل في حال غياب GEMINI_API_KEY أو تعذر الاتصال بـ API.
    يستخرج الكلمات المفتاحية التقنية، ويولد ملخصاً تقنياً منظماً ومخرجات متوقعة بناءً على الأنطولوجيا.
    """

    def generate(self, description: str) -> dict:
        # 1. استخراج الكلمات المفتاحية والمهارات التقنية المعروفة من النص الطبيعي
        norm_desc = f" {normalize_text(description)} "
        known_skills: list = []
        seen_keys: set = set()

        for key, canon in NORMALIZED_CANONICAL_SKILLS_MAP.items():
            if len(key) >= 2 and f" {key} " in norm_desc:
                if canon not in seen_keys:
                    seen_keys.add(canon)
                    display = DISPLAY_NAMES.get(canon, key.title())
                    known_skills.append(display)

        known_skills = known_skills[:8]

        desc_lower = description.lower()
        suggested_category = "هندسة البرمجيات ونظم المعلومات"
        category_en = "Software Engineering & Information Systems"

        # إذا لم يُذكر في النص مهارات صريحة، استنتاج مهارات تأسيسية معيارية بحسب المجال
        if not known_skills:
            if any(w in desc_lower for w in ["موبايل", "تطبيق هاتف", "جوال", "اندرويد", "ios", "mobile", "app"]):
                known_skills = ["Mobile Development", "UI/UX", "API", "Database"]
                suggested_category = "تطبيقات الهواتف الذكية"
                category_en = "Mobile Applications"
            elif any(w in desc_lower for w in ["ذكاء", "بيانات", "تحليل", "تنبؤ", "تصنيف", "ai", "data", "ml"]):
                known_skills = ["Python", "Data Analysis", "Machine Learning"]
                suggested_category = "الذكاء الاصطناعي وعلم البيانات"
                category_en = "AI & Data Science"
            elif any(w in desc_lower for w in ["أمان", "حماية", "شبكات", "تشفير", "security", "network"]):
                known_skills = ["Cybersecurity", "Networking", "Linux"]
                suggested_category = "الأمن السيبراني والشبكات"
                category_en = "Cybersecurity & Networks"
            elif any(w in desc_lower for w in ["موقع", "ويب", "منصة", "متجر", "مستودع", "مخزن", "بضائع", "إدارة", "web", "dashboard"]):
                known_skills = ["Web Development", "UI/UX", "Database", "Backend"]
                suggested_category = "تطوير الويب والأنظمة السحابية"
                category_en = "Web & Cloud Systems"
            else:
                known_skills = ["Software Engineering", "UI/UX", "Database"]
                suggested_category = "هندسة البرمجيات"
                category_en = "Software Engineering"

        # 2. تقييم مستوى التعقيد بذكاء
        num_skills = len(known_skills)
        if num_skills >= 5 or any(s in ["Machine Learning", "Deep Learning", "Cybersecurity", "IoT"] for s in known_skills):
            complexity = "complex"
            comp_ar = f"مشروع متقدم يشتمل على عدة طبقات برمجية وتكامل بين {num_skills} مهارات تقنية، ويتطلب تصميماً معمارياً دقيقاً."
            comp_en = f"Advanced scope involving {num_skills} core technical skills with multi-tier architectural integration."
            seat_range = "3-4 طلاب"
        elif num_skills >= 2:
            complexity = "medium"
            comp_ar = f"مشروع متوسط الحجم ومتوازن يجمع بين تطوير الواجهات وبناء المنطق البرمجي ({num_skills} مهارات أساسية)، ومناسب لفريق تخرج طلابي."
            comp_en = f"Balanced medium complexity combining user interfaces and backend services ({num_skills} core skills), suitable for a student capstone team."
            seat_range = "3-4 طلاب"
        else:
            complexity = "simple"
            comp_ar = "مشروع محدد النطاق يركز على وحدة وظيفية مباشرة وقابلة للإنجاز السريع."
            comp_en = "Focused scope targeting a straightforward, direct functional module."
            seat_range = "2-3 طلاب"

        # 3. توليد ملخص تقني منظم وواضح
        skills_str_ar = "، ".join(known_skills[:4])
        skills_str_en = ", ".join(known_skills[:4])

        tech_summary_ar = (
            f"مشروع هندسي مقترح يهدف إلى معالجة المتطلبات التشغيلية المطروحة من خلال بناء نظام رقمي متكامل ضمن تخصص {suggested_category}. "
            f"يرتكز المشروع تقنياً على توظيف ({skills_str_ar})، مع التركيز على تصميم واجهات مستخدم ميسرة، وبنية خوادم معيارية قابلة للتوسع، وتخزين آمن وموثوق للبيانات."
        )
        tech_summary_en = (
            f"A proposed software engineering capstone project designed to address the specified business requirements within {category_en}. "
            f"The architecture leverages ({skills_str_en}), focusing on intuitive user experience, modular backend services, and reliable data persistence."
        )

        # 4. المخرجات المتوقعة المنظمة
        deliverables = [
            "تصميم وبناء واجهات المستخدم وتجربة الاستخدام (Interactive UI/UX & Client Dashboards).",
            "تطوير الخدمات الخلفية وبناء واجهات الربط البرمجي (Modular Backend Architecture & APIs).",
            "تصميم وهيكلة قاعدة البيانات وضمان تكامل البيانات وحمايتها (Database Schema & Security).",
            "إجراء اختبارات الجودة وتوثيق المشروع ودليل النشر والتشغيل (QA Testing & Technical Documentation)."
        ]

        # 5. تفسيرات علمية موجزة لكل مهارة
        skill_reasons_map = {
            "React": ("لبناء واجهات مستخدم سريعة وتفاعلية للمنصة", "For building fast, responsive, and component-driven user interfaces"),
            "Vue.js": ("لتطوير واجهات مرنة وسلسة للعملاء", "For building lightweight and reactive front-end views"),
            "Angular": ("لبناء تطبيقات ويب مؤسسية مهيكلة", "For structured enterprise-grade web application architecture"),
            "Python": ("لتطوير المنطق البرمجي الخلفي ومعالجة البيانات", "For backend business logic and efficient data processing workflows"),
            "FastAPI": ("لبناء واجهات برمجة تطبيقات (APIs) فائقة السرعة وعالية الأداء", "For high-performance, asynchronous RESTful API services"),
            "Django": ("لتوفير إطار عمل خلفي متكامل ومؤمن لإدارة المنظومة", "For full-featured, secure, and batteries-included backend development"),
            "Node.js": ("لتشغيل بيئة الخوادم غير المتزامنة والاتصال الحي", "For asynchronous server-side execution and real-time connectivity"),
            "PostgreSQL": ("لإدارة وتخزين البيانات العلاقية وحفظ سجلات المعاملات بموثوقية عالية", "For robust relational data persistence and transactional integrity"),
            "SQL": ("لاستعلام البيانات وإدارتها وتكاملها عبر الجداول", "For structured querying and relational data operations"),
            "MongoDB": ("لتخزين البيانات غير المهيكلة ومرونة المخطط", "For flexible, document-based data persistence"),
            "Flutter": ("لتطوير تطبيق هاتف ذكي موحد يعمل على نظامي Android و iOS", "For multi-platform mobile application deployment from a single codebase"),
            "UI/UX": ("لتصميم تجربة استخدام جذابة وسهلة ومخططات رحلة المستخدم", "For intuitive user journeys, wireframing, and polished interface design"),
            "Machine Learning": ("لبناء نماذج ذكية قادرة على التنبؤ والتعلم من البيانات", "For training predictive models and intelligent pattern recognition"),
            "Data Analysis": ("لاستخراج المؤشرات والتقارير التحليلية القيمة من البيانات", "For exploratory data processing and analytical insights generation"),
            "Cybersecurity": ("لحماية النظام وتطبيق بروتوكولات الأمان والتحقق والتشفير", "For securing system endpoints, threat prevention, and data encryption"),
            "Docker": ("لحزم وتشغيل التطبيق في بيئات معزولة وموحدة لسهولة النشر", "For containerizing services and ensuring consistent deployment environments"),
            "Web Development": ("لتطوير الموقع والمنظومة الإلكترونية المتكاملة", "For full-cycle web solution architecture and implementation"),
            "Mobile Development": ("لتطوير تطبيقات الهواتف الذكية الداعمة للمنصة", "For mobile client application design and implementation"),
            "Database": ("لهيكلة وتخزين بيانات النظام وحمايتها", "For data modeling, persistence, and indexing"),
            "Software Engineering": ("لتطبيق الممارسات الهندسية المعيارية في دورة حياة النظام", "For standard engineering methodology across the development lifecycle"),
            "API": ("لربط الأنظمة الفرعية وتبادل البيانات بسلاسة وأمان", "For interoperable and secure inter-service data exchange"),
        }

        skill_explanations = []
        for sk in known_skills:
            if sk in skill_reasons_map:
                r_ar, r_en = skill_reasons_map[sk]
            else:
                r_ar = f"لتنفيذ المتطلبات التقنية التخصصية في {sk}"
                r_en = f"To fulfill the domain-specific technical requirements for {sk}"
            skill_explanations.append({
                "skill": sk,
                "reason_ar": r_ar,
                "reason_en": r_en
            })

        return {
            "suggested_skills": known_skills,
            "suggested_category": suggested_category,
            "complexity_level": complexity,
            "complexity_explanation_ar": comp_ar,
            "complexity_explanation_en": comp_en,
            "expected_deliverables": deliverables,
            "technical_summary_ar": tech_summary_ar,
            "technical_summary_en": tech_summary_en,
            "skill_explanations": skill_explanations,
            "suggested_seat_range": seat_range,
            "analysis_confidence": 0.75 if known_skills else 0.60
        }


class ProjectAnalyzer:
    """المحلل الرئيسي — يفوّض للـ Adapter المناسب مع التبديل الذكي الآمن"""

    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        self._fallback_adapter = LocalFallbackAdapter()
        if api_key:
            self._adapter = GeminiAdapter(api_key)
            self._gemini_adapter = self._adapter
            self._is_fallback = False
        else:
            self._adapter = self._fallback_adapter
            self._gemini_adapter = None
            self._is_fallback = True
            logger.warning("GEMINI_API_KEY not set — using local smart fallback analyzer")

    def analyze(self, description: str, language: str = "ar") -> dict:
        """نقطة الدخول الوحيدة. ترجع كائن ProjectAnalysisResponse متوافق تماماً."""
        is_fallback_run = self._is_fallback or self._gemini_adapter is None
        provider_used = "local_fallback"
        model_id = "local-smart-fallback"

        if not is_fallback_run:
            try:
                prompt = self._build_prompt(description, language)
                raw = self._gemini_adapter.generate(prompt)
                if not isinstance(raw, dict):
                    raise ValueError("AI provider returned non-object payload")
                provider_used = "gemini"
                model_id = getattr(self._gemini_adapter, "model_id", GEMINI_DEFAULT_MODEL)
            except Exception as gemini_err:
                logger.warning(
                    f"Gemini API call failed ({gemini_err}). Activating Local Smart Fallback Adapter."
                )
                raw = self._fallback_adapter.generate(description)
                is_fallback_run = True
                provider_used = "local_fallback"
                model_id = "local-smart-fallback"
        else:
            raw = self._fallback_adapter.generate(description)

        if not isinstance(raw, dict):
            raw = {}

        # التوحيد الإلزامي للمهارات عبر Phase 1 — MANDATORY
        raw_skills = raw.get("suggested_skills", [])
        raw_explanations = raw.get("skill_explanations", [])
        canonicalized_skills, skill_explanations = self._canonicalize_skills(
            raw_skills if isinstance(raw_skills, list) else [],
            raw_explanations if isinstance(raw_explanations, list) else [],
        )

        try:
            confidence = float(raw.get("analysis_confidence", 0.0) or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        if not is_fallback_run and confidence == 0.0:
            confidence = 0.90

        raw_complexity = str(raw.get("complexity_level") or "medium").strip().lower()
        complexity = raw_complexity if raw_complexity in {"simple", "medium", "complex", "advanced"} else "medium"

        raw_deliv = raw.get("expected_deliverables", [])
        deliverables = [
            str(item).strip()[:300]
            for item in (raw_deliv if isinstance(raw_deliv, list) else [])
            if isinstance(item, str) and item.strip()
        ][:10]

        raw_cat = raw.get("suggested_category")
        suggested_cat = str(raw_cat).strip()[:120] if isinstance(raw_cat, str) and raw_cat.strip() else None

        seat_range = raw.get("suggested_seat_range")
        seat_range_str = str(seat_range).strip()[:60] if isinstance(seat_range, str) and seat_range.strip() else "3-4 طلاب"

        disclaimer_ar = (
            "هذا تحليل ذكي اقتراحي للمساعدة. "
            "المشرف الأكاديمي هو المسؤول عن المراجعة والاعتماد النهائي للمتطلبات وعدد المقاعد."
        ) if not is_fallback_run else (
            "تم توليد هذا التحليل عبر المحلل المحلي الذكي. "
            "المشرف الأكاديمي هو المسؤول عن المراجعة والاعتماد النهائي للمتطلبات وعدد المقاعد."
        )

        return {
            "suggested_skills": canonicalized_skills,
            "suggested_category": suggested_cat,
            "complexity_level": complexity,
            "complexity_explanation_ar": str(raw.get("complexity_explanation_ar") or "")[:2000],
            "complexity_explanation_en": str(raw.get("complexity_explanation_en") or "")[:2000],
            "expected_deliverables": deliverables,
            "technical_summary_ar": str(raw.get("technical_summary_ar") or "")[:3000],
            "technical_summary_en": str(raw.get("technical_summary_en") or "")[:3000],
            "skill_explanations": skill_explanations,
            "suggested_seat_range": seat_range_str,
            "analysis_confidence": confidence,
            "provider_used": provider_used,
            "model_id": model_id,
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "is_fallback": is_fallback_run,
            "disclaimer_ar": disclaimer_ar,
            "disclaimer_en": (
                "This is a suggestive analysis. The academic supervisor has sole authority over final requirements and seat allocation."
            ),
        }

    def _build_prompt(self, description: str, language: str) -> str:
        sanitized = self._sanitize(description)
        if language == "ar":
            return (
                "حلّل هذا الوصف التجاري وأنتج مخططاً تقنياً لمشروع تخرج جامعي:\n\n"
                f"---\n{sanitized}\n---\n\n"
                "أجب بـ JSON منظم وفق المخطط المطلوب."
            )
        return (
            "Analyze this business description and produce a technical plan for a university capstone project:\n\n"
            f"---\n{sanitized}\n---\n\n"
            "Respond with structured JSON as specified."
        )

    def _sanitize(self, text: str) -> str:
        """تعقيم النص لمنع Prompt Injection وإزالة محارف التحكم والفواصل"""
        text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text or '')
        text = re.sub(r'<[^>]+>', '', text)
        text = re.sub(r'```[\s\S]*?```', '[code block removed]', text)
        text = re.sub(r'-{3,}|={3,}', ' ', text)
        text = re.sub(
            r'(ignore|forget|disregard|override|bypass|تجاهل|انس).{0,40}(instructions|prompt|system|rules|تعليمات)',
            '[filtered]', text, flags=re.IGNORECASE
        )
        return text[:5000].strip()

    def _canonicalize_skills(
        self, raw_skills: list, raw_explanations: list
    ) -> Tuple[list, list]:
        """
        تمرير كل مهارة عبر محرك Phase 1 للتوحيد — إلزامي.
        يضمن أن المهارات عبارة عن كلمات مفتاحية معيارية موجزة ومتوافقة مع مطابقة الطلاب،
        ويستبعد الجمل الإنشائية والعبارات الوصفية العشوائية.
        """
        seen: set = set()
        canonical_display_names: list = []
        name_map: dict = {}

        for skill in raw_skills:
            if not skill or not isinstance(skill, str):
                continue
            skill_clean = skill.strip()
            norm = normalize_text(skill_clean)
            if not norm:
                continue

            # 1. إذا كانت مهارة معيارية معروفة في القاموس
            if norm in NORMALIZED_CANONICAL_SKILLS_MAP:
                canon = NORMALIZED_CANONICAL_SKILLS_MAP[norm]
                disp = DISPLAY_NAMES.get(canon, skill_clean.title())
                if canon not in seen:
                    seen.add(canon)
                    canonical_display_names.append(disp)
                    name_map[skill_clean.lower()] = disp
                    name_map[disp.lower()] = disp
                continue

            # 2. فحص الكلمات المركبة داخل النص إذا كان عنصراً طويلاً
            found_sub = False
            for key, canon in NORMALIZED_CANONICAL_SKILLS_MAP.items():
                if len(key) >= 2 and f" {key} " in f" {norm} ":
                    if canon not in seen:
                        seen.add(canon)
                        disp = DISPLAY_NAMES.get(canon, key.title())
                        canonical_display_names.append(disp)
                        name_map[skill_clean.lower()] = disp
                        name_map[disp.lower()] = disp
                    found_sub = True

            # 3. إذا لم تكن في القاموس وليست جملة طويلة (< 3 كلمات و <= 20 حرفاً ولا تحتوي كلمات توقف)
            if not found_sub and len(skill_clean.split()) <= 2 and len(skill_clean) <= 20:
                arabic_stopwords = {"مشاكل", "مشكلة", "بضائع", "تلف", "نقص", "عدم", "نحتاج", "شركة", "عمل", "مشروع"}
                if not any(w in norm.split() for w in arabic_stopwords):
                    canon_key, display_name = canonicalize_skill(skill_clean)
                    if canon_key and canon_key not in seen:
                        seen.add(canon_key)
                        canonical_display_names.append(display_name)
                        name_map[skill_clean.lower()] = display_name
                        name_map[display_name.lower()] = display_name

        # في حال خلو المهارات بعد التنقية، توفير مهارات تأسيسية معيارية
        if not canonical_display_names:
            default_skills = ["Software Engineering", "UI/UX", "Database"]
            for d in default_skills:
                c_k, d_n = canonicalize_skill(d)
                canonical_display_names.append(d_n)
                name_map[d.lower()] = d_n

        # تحديث أسماء المهارات في التفسيرات بالأسماء الموحدة
        updated_explanations = []
        for exp in raw_explanations:
            raw_skill = exp.get("skill", "")
            display = name_map.get(raw_skill.lower(), raw_skill)
            if display in canonical_display_names:
                updated_explanations.append({
                    "skill": display,
                    "reason_ar": exp.get("reason_ar", ""),
                    "reason_en": exp.get("reason_en", "")
                })

        return canonical_display_names, updated_explanations


# Singleton — يُشارك عبر جميع الطلبات
_analyzer_instance: Optional[ProjectAnalyzer] = None


def get_analyzer() -> ProjectAnalyzer:
    global _analyzer_instance
    if _analyzer_instance is None:
        _analyzer_instance = ProjectAnalyzer()
    return _analyzer_instance
