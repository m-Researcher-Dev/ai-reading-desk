# AI Reading Desk — راهنمای Agentها

اپلیکیشن Desktop با Python و PySide6 (رابط فارسی RTL) برای مطالعه PDF، دیکشنری محلی، ترجمه با Hy-MT3 و واژه‌نامه سه‌لایه.

## اجرا و تست

- تست‌ها: `.venv/Scripts/python.exe -m pytest tests -q`
- اجرای برنامه: `.venv/Scripts/python.exe app/main.py`
- بررسی خطای نگارشی: `.venv/Scripts/python.exe -m compileall -q app scripts tests`

## مهارت‌های طراحی (Design Skills) — نصب پروژه‌محور

این مهارت‌ها فقط برای همین پروژه در `.claude/skills/` نصب شده‌اند (نه Global). هر مهارت یک پوشه با `SKILL.md` است و فایل `LICENSE` اصلی خود را نگه داشته است.
هنگام کار روی رابط کاربری، این فایل‌ها را بخوانید و از اصول و چک‌لیست‌هایشان استفاده کنید:

| مهارت | مسیر | کاربرد در این پروژه |
|---|---|---|
| ui-designer | `.claude/skills/ui-designer/SKILL.md` | معماری اطلاعات، سلسله‌مراتب بصری، طراحی صفحه و کامپوننت |
| usability-psychologist | `.claude/skills/usability-psychologist/SKILL.md` | کاهش بار شناختی، شفافیت وضعیت‌ها و بازخورد به کاربر |
| accessibility-engineer | `.claude/skills/accessibility-engineer/SKILL.md` | دسترس‌پذیری، Focus، کنتراست، کیبورد و خواننده صفحه |
| creative-coder | `.claude/skills/creative-coder/SKILL.md` | انیمیشن و ریزتعامل‌ها (در Qt با QPropertyAnimation/QSS) |
| frontend-implementation | `.claude/skills/frontend-implementation/SKILL.md` | پیاده‌سازی منظم و حذف جزئیات اضافه — برای Desktop/PySide6 |
| ui-ux-pro-max | `.claude/skills/ui-ux-pro-max/SKILL.md` | سبک‌های بصری، پالت رنگ، جفت‌فونت و راهنمای UX |
| color-expert | `.claude/skills/color-expert/SKILL.md` | ساخت و بررسی پالت رنگ و نسبت کنتراست |
| design-tokens | `.claude/skills/design-tokens/SKILL.md` | توکن‌های رنگ/فاصله/تایپوگرافی در `app/ui/theme.py` |
| design-system | `.claude/skills/design-system/SKILL.md` | قوانین نگهداری Design System |
| motion-design | `.claude/skills/motion-design/SKILL.md` | حرکت‌های سریع و هدفمند |
| platform-design-skills | `.claude/skills/web-design-guidelines/SKILL.md` و پوشه‌های `*-design-guidelines` | راهنمای پلتفرم‌ها (فقط اصول، نه کد وب) |
| ui-craft (+ editorial/minimal/dense) | `.claude/skills/ui-craft/SKILL.md` و پوشه‌های `ui-craft-*` | ریزه‌کاری بصری و چک‌لیست‌های polish |
| design (scanadi) | `.claude/skills/design/SKILL.md` | ساخت نمونه اولیه بصری و بررسی چند جهت طراحی؛ متناسب با پروژه Desktop تنظیم شود |
| پروسه‌های همراه | `.claude/skills/redesign/`, `critique/`, `polish/`, `typeset/`, `tokens/`, `audit/` | بازبینی و بهبود گام‌به‌گام طراحی |

نکته: این پروژه Python/PySide6 است، نه Web. از این مهارت‌ها برای **اصول** طراحی، رنگ، تایپوگرافی، دسترس‌پذیری و ارزیابی استفاده کنید؛ کد React/Tailwind/مرورگر را وارد پروژه نکنید. پیاده‌سازی نهایی باید در `app/ui/theme.py` (Design System و سه سبک) و ویجت‌های PySide6 باشد.

مرجع‌ها:
- https://github.com/mae616/design-skills
- https://github.com/podo/design-agent-skills
- https://github.com/scanadi/design-skill

## Design System پروژه

- سه سبک: `light` (Editorial Light)، `dark` (Midnight Research)، `warm` (Warm Paper) در `app/ui/theme.py` با مجموعه Token مشترک.
- سبک انتخاب‌شده در جدول `settings` (کلید `theme`) ذخیره می‌شود.
- ویجت‌های مشترک وضعیت (Badge) با `role="badge"` و `tone` در `app/ui/widgets.py`.
