# خطوات رفع السايت بداتابيز Supabase — واحدة واحدة

الهدف: السايت يبقى له لينك على الإنترنت (Vercel)، والبيانات تتحفظ
على طول في داتابيز PostgreSQL خارجية على Supabase، زي صاحبك بالظبط.
أي حجز أو حساب جديد على اللينك هيفضل محفوظ ومش هيرجع للبيانات
التجريبية.

> ⚠️ **تحذير مهم:** باسورد الداتابيز سر. متبعتوش لحد، ومتحطوش في
> أي ملف يترفع على GitHub. مكانه الوحيد هو خانة Environment
> Variables في Vercel (خطوة 4).

---

## الخطوة 1: اعمل حساب ومشروع على Supabase

1. افتح **supabase.com** ودوس **Start your project**.
2. اختار **Continue with GitHub** (أو اعمل حساب بالإيميل).
   لو معندكش حساب GitHub، اعمله الأول من **github.com** → **Sign up**.
3. دوس **New project**.
4. اكتب اسم المشروع: `cardiology-his`
5. خانة **Database Password**: اكتب باسورد قوي من عندك، واحفظه
   عندك في مكان آمن (هنحتاجه في الخطوة اللي بعدها).
6. اختار أقرب **Region** (مثلاً Frankfurt أو أي اختيار، مش فارقة).
7. دوس **Create new project** واستنى دقيقة أو اتنين لحد ما يجهز.

## الخطوة 2: هات لينك الاتصال بالداتابيز (Connection String)

1. جوه مشروعك في Supabase، دوس زرار **Connect** اللي فوق.
2. اختار تبويب **Transaction pooler** (مهم: دي المناسبة لـ Vercel).
3. هتلاقي لينك شكله كده:

   `postgresql://postgres.abcdefgh:[YOUR-PASSWORD]@aws-0-eu-central-1.pooler.supabase.com:6543/postgres`

4. انسخ اللينك، واستبدل `[YOUR-PASSWORD]` بالباسورد اللي عملته
   في الخطوة 1 (من غير القوسين). ده هو الـ **DATABASE_URL**.
5. احفظ اللينك الكامل عندك مؤقتاً، هنحطه في Vercel في الخطوة 4.
   **متبعتهوش لحد ومترفعوش على GitHub.**

## الخطوة 3: ارفع الكود على GitHub

1. فك ضغط ملف `Cardiology_Phase2_v3_Deploy.zip` وافتح الفولدر.
2. افتح **github.com** وسجل دخول.
3. دوس علامة **+** اللي فوق على اليمين، واختار **New repository**.
4. اسم الـ repository: `cardiology-his`، وسيب الباقي زي ما هو،
   ودوس **Create repository**.
5. دوس على لينك **uploading an existing file**.
6. ارجع لفولدر المشروع، دوس **Ctrl+A** عشان تحدد كل اللي جوه
   الفولدر، واسحبهم وحطهم في صفحة GitHub.
   خلي بالك: اسحب **اللي جوه الفولدر**، مش الفولدر نفسه.
7. استنى لما الرفع يخلص، ودوس **Commit changes**.

## الخطوة 4: ارفع على Vercel وحط DATABASE_URL

1. افتح **vercel.com** ودوس **Sign Up** ثم **Continue with GitHub**.
2. دوس **Add New...** ثم **Project**.
3. هتلاقي `cardiology-his` في القائمة، دوس **Import** اللي جنبها.
4. **قبل ما تدوس Deploy**: افتح قسم **Environment Variables**.
5. في خانة **Key** اكتب: `DATABASE_URL`
6. في خانة **Value** الصق لينك الاتصال الكامل من الخطوة 2
   (اللي فيه الباسورد بتاعك مكان `[YOUR-PASSWORD]`).
7. دوس **Add**.
8. دلوقتي دوس **Deploy** واستنى دقيقة لحد ما يخلص.
9. دوس **Visit** — اللينك اللي هيفتح هو لينك السايت بتاعك،
   ابعته لأي حد.

## الخطوة 5: اتأكد إن كل حاجة شغالة

1. افتح اللينك، المفروض الصفحة الرئيسية تفتح بالدكاترة والخدمات.
   (أول مرة تفتح ممكن تاخد ثواني زيادة عشان الجداول والبيانات
   التجريبية بتتعمل تلقائياً في Supabase.)
2. سجل دخول بالأدمن: `admin@cardio.his` / `admin123`
3. اعمل حساب مريض جديد من **Register**، وبعدين اقفل الصفحة
   وافتحها تاني وسجل دخول بالحساب الجديد. لو دخل، يبقى البيانات
   بتتحفظ على طول في Supabase وكل حاجة تمام ✅

حسابات التجربة:
- أدمن: `admin@cardio.his` / `admin123`
- دكتورة: `sara@cardio.his` / `doctor123`
- مريض: `ahmed@patient.his` / `patient123`

## لو حصلت مشكلة

- **السايت بيفتح بس البيانات بترجع للتجريبية:** يبقى DATABASE_URL
  مش محطوط أو غلط. من Vercel: مشروعك → **Settings** →
  **Environment Variables** واتأكد إن `DATABASE_URL` موجود، وبعدين
  **Deployments** → آخر deployment → **⋯** → **Redeploy**.
- **خطأ في الاتصال بالداتابيز:** اتأكد إنك استبدلت `[YOUR-PASSWORD]`
  بالباسورد الصح من غير قوسين، وإنك اخترت **Transaction pooler**
  مش Direct connection.
- **نسيت باسورد الداتابيز:** من Supabase: مشروعك → **Settings** →
  **Database** → **Reset database password**، وبعدين حدّث
  DATABASE_URL في Vercel واعمل Redeploy.
