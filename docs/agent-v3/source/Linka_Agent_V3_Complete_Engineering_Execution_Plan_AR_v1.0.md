# LINKA AGENT V3

## الخطة الهندسية الشاملة للتصميم والتنفيذ والاختبار والإطلاق

**نوع الوثيقة:** Engineering Execution Plan & Delivery Contract\
**الإصدار:** 1.0\
**التاريخ:** 12 ديسمبر 2026\
**المشروع:** Linka AI\
**المستودع المرجعي:** `GirgesAdam/Linka_AI`\
**مرجع Business Logic:**
`Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md`\
**النطاق:** إغلاق V1، إيقاف V2، وبناء Agent V3 مستقل.\
**حالة الوثيقة:** خطة تنفيذ مقترحة ومرجع للتكليف الهندسي؛ لا تمنح موافقة
تلقائية على الدمج أو النشر أو حذف بيانات Production.

------------------------------------------------------------------------

# 1. الملخص التنفيذي

الهدف هو بناء **Linka Agent V3** باعتباره Customer Communication Agent
شاملًا لإدارة تواصل العميل مع العيادة طوال دورة تعامله معها، وليس مجرد
Booking Agent.

سيتم بناء V3 بمعمارية جديدة ومستقلة عن معمارية Agent V2. لا نريد ترقية
V2 تدريجيًا، ولا إعادة استخدام تصميمه أو تدفقاته أو Prompts أو Intent
Classifier أو Conversation Orchestration. يمكن فقط إعادة استخدام أجزاء
Domain أو Integrations من المستودع الحالي بعد فحصها وإثبات استقلالها عن
Agent V1/V2 وتوافقها مع Business Logic المعتمدة.

تتكون خطة الانتقال من ثلاثة مسارات:

1.  **V1:** حذفه من Source Code بشكل آمن بعد إثبات عدم اعتماد أي مسار حي
    عليه.
2.  **V2:** إيقاف تشغيله ومنع جميع طرق تشغيله أو الرجوع إليه، مع
    الاحتفاظ بكوده مجمدًا كمرجع مؤقت. لا يُحذف كوده الآن.
3.  **V3:** تصميمه وتنفيذه واختباره بصورة مستقلة. بعد نجاحه واعتماد
    تشغيله، يُنفذ مشروع حذف V2 في مرحلة منفصلة.

لا يعني إيقاف Agent إيقاف تطبيق Linka أو قاعدة البيانات أو WhatsApp
Integration أو خدمات العيادة المشتركة. يجب تعطيل مسارات تنفيذ Agent فقط،
مع إبقاء البنية المشتركة اللازمة للتطبيق والـDomain والاتصالات الأخرى.

## 1.1 النتيجة النهائية المطلوبة

يُعتبر المشروع ناجحًا عندما:

-   لا يوجد Agent V1 في Source Code أو Runtime أو مسارات Fallback.
-   لا يستطيع Agent V2 استقبال أو معالجة أو الرد على أي رسالة أو تشغيل
    أي إجراء تلقائيًا.
-   تكون نسخة V2 محفوظة ومجمدة حتى اجتياز بوابة نجاح V3.
-   يعمل V3 بمعمارية مستقلة وواضحة وقابلة للاختبار والتوسع.
-   يفهم V3 نوايا العميل وسياق المحادثة والردود على WhatsApp Templates.
-   يدير مهام العميل المتعددة والمستمرة دون فقد السياق أو فرض ترتيب
    أسئلة ثابت.
-   ينفذ القدرات من خلال أدوات وDomain Services موثوقة.
-   يلتزم بجميع قرارات Business Logic المعتمدة.
-   يجتاز اختبارات الوظائف والتكامل والأمان والموثوقية وتقييمات الموديل.
-   تكون لديه Observability وEvaluation وRollback وخطة تشغيل موثقة.
-   يتم حذف V2 بعد نجاح V3 واعتماد الانتقال إليه، وليس قبله.

------------------------------------------------------------------------

# 2. القرارات والقيود المعتمدة

## 2.1 قرارات الانتقال بين الإصدارات

  -----------------------------------------------------------------------
  الإصدار                 القرار                  التوقيت
  ----------------------- ----------------------- -----------------------
  Agent V1                حذف آمن من Source Code  الآن، بعد فحص
                          وإعدادات التشغيل        الاعتماديات

  Agent V2                إيقاف كامل لجميع مسارات الآن
                          التشغيل                 

  Agent V2 Code           الاحتفاظ به مجمدًا كمرجع حتى نجاح V3
                          مؤقت                    

  Agent V3                بناء مستقل من الصفر     بعد إغلاق V1 وإيقاف V2
                          معماريًا                 والتحقق منهما

  Agent V2 Final Removal  حذف الكود والاعتماديات  مرحلة ما بعد الإطلاق
                          الخاصة به بعد نجاح V3   المعتمد
  -----------------------------------------------------------------------

## 2.2 قرارات المنتج

1.  Agent V3 شامل لإدارة تواصل العميل طوال دورة تعامله مع العيادة.
2.  Agent واحد مشترك، وليس مجموعة Agents منفصلة لكل نوع طلب.
3.  استخدام Muse Ember 1.1 باعتباره الموديل الأساسي المستهدف حاليًا، على
    أن يثبت صلاحيته بالاختبارات.
4.  اللغة الطبيعية والسياق الدلالي هما أساس فهم النوايا.
5.  لا تستخدم Hardcoded Keywords أو Regex أو Conversation Scripts لتحديد
    نية العميل أو ترتيب السؤال التالي.
6.  قواعد Business Logic والصلاحيات والتوافر والماليات تظل حتمية وموثوقة
    داخل Domain Services.
7.  ترتيب جمع معلومات الحجز مرن؛ يسأل Agent فقط عن البيانات الضرورية
    الناقصة.
8.  رد العميل على Template لا يعني تلقائيًا موافقته على الإجراء المتوقع.
9.  لا يتم تنفيذ عملية حساسة دون الصلاحية والموافقة المطلوبة.
10. لا يعلن Agent نجاح أي عملية قبل التأكد من نجاحها في النظام.

## 2.3 قرارات إدارة الكود والإصدارات

-   GitHub هو المصدر الأساسي للحقيقة.
-   يبدأ العمل من أحدث `main` بعد التحقق من SHA والحالة الفعلية
    للمستودع.
-   لا يُفترض أن أي تقرير قديم يصف الحالة الحالية دون إعادة التحقق.
-   كل تغيير في Feature Branch واضح.
-   كل PR محدود النطاق، وله اختبارات ونتائج فعلية.
-   لا دمج دون موافقة المالك.
-   لا Deployment إلى Production دون موافقة المالك.
-   لا تعديل على بيانات Production لأغراض الاختبار.
-   لا حذف لبيانات أو Migrations أو Integrations مشتركة دون إثبات عدم
    الحاجة إليها وموافقة مناسبة.
-   لا يُعاد استخدام أي مكون من V1/V2 لمجرد أنه موجود؛ يجب إثبات سلامته
    واستقلاله.

------------------------------------------------------------------------

# 3. مرجع Business Logic الملزم

الوثيقة `Linka_V3_Product_Business_Logic_v1.7_FINAL_HANDOVER_AR.md` هي
عقد سلوك المنتج الذي يجب أن يلتزم به V3.

تتضمن الوثيقة 28 قرارًا معتمدًا تراكميًا، بما في ذلك OD-08a، وقرارات جمع
معلومات الحجز بترتيب مرن، ونطاق Customer Communication Agent الشامل.

## 3.1 قواعد ملزمة يجب عدم تغييرها أثناء التصميم

-   تأكيد حضور العميل مسموح في اليوم السابق للموعد أو يوم الموعد قبل
    بدايته فقط.
-   طلب إلغاء موعد مرتبط بباقة يُحوّل للريسبشن.
-   إلغاء موعد مدفوع يُحوّل بالكامل للريسبشن دون إلغاء تلقائي.
-   يتم فحص أهلية الباقة لكل خدمة بشكل مستقل.
-   يتم عرض السعر أو تغطية الباقة قبل الحجز وانتظار موافقة العميل.
-   اختيار الطبيب تلقائيًا وفق سياسة التوزيع المعتمدة، مع مراعاة سجل
    الخدمات والتوزيع المتوازن.
-   إعادة الجدولة مع خصم مسموحة فقط إذا أمكن الحفاظ على السعر والخصم
    والمدفوعات بالكامل دون تسوية؛ وإلا تُحوّل للريسبشن.
-   الخدمة الإضافية لها جهاز مستقل عند الحاجة، والافتراضي أن تتبع جهاز
    الخدمة الأساسية ما لم يحدد العميل جهازًا آخر.
-   لا يجب أن يفرض Agent تمييزًا لغويًا بين Primary وAdditional عند مخاطبة
    العميل؛ يعرض الخدمات بصورة طبيعية.
-   عند عدم توافق الجهاز الافتراضي، يُختار الجهاز الوحيد المتوافق
    تلقائيًا، وإذا تعددت الأجهزة المتوافقة تُعرض الاختيارات والأسعار.
-   إذا لم يوجد طبيب واحد متوافق مع كل الخدمات، يمكن اقتراح مواعيد
    متتالية مع أطباء مختلفين بعد موافقة العميل.
-   عند وجود تاريخ سابق لخدمات متعددة، تُراعى أولوية الطبيب الذي قدم أكبر
    عدد من الخدمات المطلوبة سابقًا، ثم الأقل عددًا من المواعيد، وفق
    القرارات المعتمدة.
-   إضافة أو حذف خدمة من موعد قائم تخضع لشروط التوافق والتوافر والسعر
    والموافقة والأثر المالي.
-   يسمح باستخدام الباقة النشطة والمتاحة حتى إذا لم يُسدد ثمنها بالكامل؛
    التحصيل مسؤولية الريسبشن.
-   في العيادة ذات الفرع الواحد، يُختار الفرع تلقائيًا دون سؤال غير ضروري.
-   آخر فرع زاره العميل له الأولوية وفق سياسة الفروع المعتمدة.
-   تعديل الخدمات بعد Check-in مسموح فقط قبل بدء الخدمة ووفق القيود
    المعتمدة.
-   حذف الخدمة الممثلة داخليًا كـPrimary Service يُحوّل للريسبشن.
-   يمكن تحرير الجلسة المحجوزة وإرجاعها للباقة فقط إذا كانت Reserved
    وغير مستهلكة ولا توجد دفعات أو تسوية مالية؛ وإلا فالتحويل للريسبشن.
-   إضافة خدمة تتطلب طبيبًا آخر إلى زيارة قائمة قد تنشئ موعدًا متتاليًا ضمن
    الزيارة المنطقية نفسها بعد التحقق والموافقة.
-   عرض التوافر يكون بفترات ديناميكية محسوبة من الحجوزات والموارد، وليس
    قائمة ساعات ثابتة.
-   إذا طلب العميل وقتًا محددًا، يُفحص أولًا؛ إذا لم يكن متاحًا تعرض فترات
    التوافر الديناميكية المناسبة.
-   ترتيب جمع معلومات الحجز مرن، ولا يفرض Agent ترتيب أسئلة ثابتًا.
-   Agent V3 شامل لإدارة التواصل، لكن شمول التواصل لا يوسع صلاحيات
    التنفيذ.

**قاعدة:** عند وجود أي تعارض بين تنفيذ V3 وهذه الوثيقة، تكون الوثيقة
المعتمدة هي المرجع، وليس سلوك V2 أو افتراضات المطور.

## 3.2 آلية تتبع Business Logic

يجب أن يحتوي كل Capability وكل Domain Action وكل Test Case على مرجع إلى
قرارات Business Logic ذات الصلة.

ينشأ ملف Traceability يربط:

`OD Decision → Requirement → Capability → Domain Rule → Tool Contract → Test Case → PR`

لا تعتبر أي Capability مكتملة ما لم يمكن تتبع قواعدها واختباراتها.

------------------------------------------------------------------------

# 4. المرحلة صفر: تثبيت خط الأساس وفحص المستودع

**الهدف:** معرفة الحالة الحقيقية قبل أي حذف أو تعديل.

## 4.1 GitHub Baseline

1.  جلب أحدث `main`.
2.  تسجيل Commit SHA.
3.  تسجيل الفروع المفتوحة والـPRs وحالتها الفعلية.
4.  تحديد الـPRs المدمجة وغير المدمجة.
5.  مراجعة التغييرات المعلقة أو Staged في Railway وأي بيئة نشر مرتبطة.
6.  مراجعة GitHub Actions والـCI.
7.  تحديد ما إذا كانت هناك Deployments معلقة أو تلقائية.
8.  عدم دمج أو نشر أي تغيير غير متعلق بالخطة.

يجب إعادة التحقق من حالة PR #349 وأي PRs مرتبطة بـV2؛ لا يُفترض وضعها
الحالي من تقارير سابقة.

## 4.2 Repository Inventory

إنشاء خريطة للملفات والمكونات المتعلقة بـ:

-   Agent V1.
-   Agent V2.
-   Agent Prompts.
-   Intent Classification.
-   Conversation Context.
-   Active Task.
-   Turn Interpretation.
-   Tool Calling.
-   Booking Orchestration.
-   WhatsApp Inbound/Outbound.
-   Templates.
-   Background Jobs.
-   Schedulers.
-   Webhooks.
-   Customer Memory.
-   Evaluation.
-   Provider Integrations.
-   Domain Services.
-   Database Models and Migrations.
-   Shared API and Infrastructure.

لكل مكون نسجل:

  الحقل              الوصف
  ------------------ -----------------------------------------------
  Component          اسم المكون
  Source Path        موقعه في المستودع
  Version Owner      V1 / V2 / Shared / Domain
  Callers            الملفات أو الخدمات التي تستدعيه
  Dependencies       الاعتماديات
  Production Usage   هل يستخدم في مسار تشغيل حقيقي
  Removal Risk       مخاطر الحذف
  Decision           Delete / Freeze / Reuse After Audit / Replace
  Evidence           مراجع الكود والاختبارات

## 4.3 تصنيف المكونات

### V1-only

مكونات لا تخدم إلا V1، ولا يعتمد عليها أي مسار آخر.

الإجراء: حذف آمن بعد إثبات عدم وجود Callers أو Imports أو Jobs أو
Runtime References.

### V2-only

مكونات خاصة بـV2.

الإجراء: إيقافها وتجميدها الآن، وعدم حذفها حتى نجاح V3.

### Shared Infrastructure

مكونات مشتركة مثل:

-   WhatsApp transport.
-   Webhook receiver.
-   Message persistence.
-   Customer identity.
-   Clinic configuration.
-   Shared database access.
-   Common authentication.
-   Common domain APIs.

الإجراء: الاحتفاظ بها بعد فحصها، وعدم حذفها لمجرد ارتباطها بتاريخ V1/V2.

### Domain Services

مكونات تنفذ Business Logic مستقلة عن Agent.

الإجراء: تقييمها واختبارها وإعادة استخدامها إذا كانت سليمة ومتوافقة مع
V1.7. إعادة الاستخدام هنا لا تعني إعادة استخدام معمارية Agent V2.

## 4.4 مخرجات المرحلة

-   `V3_REPOSITORY_BASELINE.md`
-   `V1_V2_COMPONENT_INVENTORY.md`
-   `DEPENDENCY_AND_CALL_GRAPH.md`
-   `OPEN_PR_AND_DEPLOYMENT_STATUS.md`
-   `SHARED_DOMAIN_REUSE_ASSESSMENT.md`

**بوابة الاعتماد:** لا يبدأ الحذف قبل معرفة جميع الاعتماديات ومسارات
التشغيل.

------------------------------------------------------------------------

# 5. المرحلة الأولى: حذف V1 وإيقاف V2

هذه المرحلة تسبق بناء V3.

## 5.1 حذف V1 بشكل آمن

### أ. التحقيق

-   تحديد جميع ملفات V1.
-   تحديد Imports وCallers.
-   تحديد API Routes التي تستدعي V1.
-   تحديد Fallbacks التي تنتقل إلى V1 عند تعطيل V2.
-   تحديد Background Jobs وSchedulers.
-   تحديد WhatsApp interactive actions.
-   تحديد Tests وFixtures وPrompts.
-   تحديد إعدادات Environment Variables الخاصة به.
-   تحديد Migrations أو جداول لا يستخدمها إلا V1.

### ب. تنفيذ الحذف

بعد إثبات عدم وجود اعتماديات مشتركة:

-   حذف V1 Runtime.
-   حذف V1 Orchestration.
-   حذف V1 Prompts وIntent Classifier.
-   حذف V1-only routes وdispatch paths.
-   حذف V1-only jobs وschedulers.
-   حذف V1-only configuration.
-   حذف الاختبارات التي أصبحت غير صالحة.
-   تحديث Imports وDependency Injection.
-   تحديث Documentation.

### ج. قواعد سلامة الحذف

-   لا حذف لقاعدة بيانات أو تاريخ محادثات أو رسائل.
-   لا حذف لمعلومات العملاء أو المواعيد أو المدفوعات.
-   لا حذف لجدول أو عمود قبل إثبات أنه خاص بـV1 وغير مطلوب لأي إصدار أو
    Domain Service.
-   لا حذف لـWhatsApp Integration أو Transport.
-   لا حذف لـDomain Services لمجرد أن V1 كان يستخدمها.
-   لا Migration مدمرة أو غير قابلة للاسترجاع دون موافقة مستقلة.

### د. اختبارات V1 Removal

-   لا يوجد Import من V1.
-   لا يوجد Runtime Dispatch إلى V1.
-   لا يوجد Fallback إلى V1.
-   لا توجد V1 Background Tasks.
-   لا توجد V1-only API routes فعالة.
-   جميع Shared Services ما زالت تعمل.
-   CI ناجح.
-   لا توجد Regression في وظائف التطبيق غير المرتبطة بالـAgent.

## 5.2 إيقاف V2 بالكامل

**تعطيل Flag واحد غير كافٍ** إذا كان تعطيله يسبب Fallback إلى V1 أو إلى
أي Agent آخر.

يجب إنشاء خطة إيقاف تشمل كل مسارات التشغيل.

### مسارات يجب فحصها وإيقافها

1.  Incoming WhatsApp messages.
2.  Inbound webhook processing.
3.  Agent V2 live chat.
4.  Agent V2 orchestration.
5.  V2 fallback paths.
6.  V2 tool dispatch.
7.  Interactive WhatsApp button handlers.
8.  Background jobs.
9.  Scheduled reminders التي تستدعي Agent.
10. Outbound autonomous responses.
11. Automatic follow-ups.
12. Automatic retries التي قد تعيد تشغيل Agent.
13. Internal API endpoints التي تشغل Agent.
14. أي Worker أو Waker مسؤول عن Agent processing.

### سياسة الإيقاف

-   لا تشغيل لـV1.
-   لا تشغيل لـV2.
-   لا Fallback إلى Agent قديم.
-   لا تنفيذ تلقائي لأي Agent.
-   لا إرسال ردود آلية من مسارات Agent.
-   لا تنفيذ لحجز أو تعديل أو إلغاء عبر مسار Agent متوقف.
-   لا تعطيل للتطبيق أو خدمات العيادة المشتركة.
-   لا إيقاف لقاعدة البيانات أو WhatsApp transport لمجرد إيقاف Agent.

بما أن المالك أكد أن Agent لم يبدأ التشغيل الفعلي ولم توجد رسائل عملاء،
لا نحتاج إلى خطة انتقال لرسائل عملاء نشطة. ومع ذلك يجب التحقق من عدم
وجود Jobs أو Webhooks أو اختبارات إنتاجية يمكن أن تشغل Agent.

### نقطة تصميم مهمة

يجب ألا يؤدي إيقاف Agent إلى تشغيل إصدار آخر تلقائيًا.

يجب أن يكون النظام قادرًا على الوصول إلى حالة واضحة مثل:

`AGENT_RUNTIME_DISABLED`

وفي هذه الحالة:

-   لا يوجد Agent بديل.
-   لا توجد معالجة لغوية تلقائية.
-   لا يوجد Tool Execution من Agent.
-   لا يوجد إرسال رد تلقائي.
-   يمكن أن تظل خدمات التطبيق والاتصالات المشتركة متاحة.

يجب تنفيذ ذلك في نقاط الدخول الفعلية وليس في واجهة المستخدم فقط.

### اختبارات الإيقاف

-   اختبار Inbound message لا يشغل V1 أو V2.
-   اختبار Interactive button لا ينفذ Booking Action تلقائيًا.
-   اختبار Scheduled job لا يشغل Agent.
-   اختبار API route لا يستطيع تجاوز الإيقاف.
-   اختبار Fallback لا ينتقل إلى Agent قديم.
-   اختبار Outbound autonomous send لا يرسل ردًا.
-   اختبار أن Shared API وWhatsApp transport لا يتوقفان بلا داعٍ.
-   اختبار أن وظائف التطبيق غير المرتبطة بالـAgent لا تتأثر.

## 5.3 حفظ V2 كمرجع مؤقت

بعد إيقافه:

-   تسجيل آخر SHA معتمد.
-   حفظ Branch مرجعي أو Tag واضح.
-   توثيق حالة PRs.
-   منع أي Feature Development جديد.
-   عدم إدخال تعديلات تحسين على V2.
-   السماح فقط بإصلاح أمني أو تشغيلي ضروري للإيقاف إذا تطلب الأمر، مع
    توثيقه.
-   عدم نقل Architecture V2 إلى V3.

## 5.4 مخرجات المرحلة

-   `V1_REMOVAL_REPORT.md`
-   `V2_SHUTDOWN_REPORT.md`
-   `V2_FROZEN_REFERENCE.md`
-   `AGENT_RUNTIME_DISABLED_VERIFICATION.md`

**بوابة الاعتماد:** إثبات عدم وجود أي مسار قادر على تشغيل V1 أو V2 قبل
بدء V3.

------------------------------------------------------------------------

# 6. المرحلة الثانية: Product Requirements & Capability Specification

**الهدف:** تحويل Business Logic V1.7 إلى متطلبات تنفيذية واضحة.

## 6.1 نطاق V3

Agent شامل لإدارة تواصل العميل، ويغطي:

### A. Conversation Understanding

-   فهم العربية واللهجة المصرية.
-   فهم الرسائل القصيرة والأخطاء الإملائية.
-   فهم النوايا المتعددة.
-   فهم الضمائر والإشارات إلى مواعيد وخدمات سابقة.
-   التمييز بين طلب جديد واستكمال مهمة.
-   التمييز بين الرد على Template وتغيير الموضوع.
-   فهم الرسائل غير النصية وفق قرار المنتج المعتمد وقدرات القناة.
-   معرفة متى تكون الرسالة غامضة.

### B. Customer Information

-   التعرف على العميل بهوية موثوقة.
-   قراءة بياناته المسموح بها.
-   معرفة سجل المواعيد والخدمات.
-   معرفة آخر فرع زاره.
-   معرفة تفضيلات الطبيب.
-   قراءة بيانات الباقات والجلسات.

### C. Clinic Knowledge

-   الخدمات.
-   الأسعار.
-   المدد.
-   الفروع.
-   ساعات العمل.
-   الأطباء.
-   الأجهزة.
-   التوافق بين الخدمات والأجهزة.
-   السياسات المعتمدة.
-   تعليمات ما قبل وما بعد الخدمة.

### D. Booking

-   حجز خدمة واحدة أو أكثر.
-   اختيار الفرع والطبيب والجهاز.
-   التوافر الديناميكي.
-   المواعيد المتتالية.
-   السعر وتغطية الباقة.
-   موافقة العميل.
-   إنشاء الحجز والتحقق من نجاحه.

### E. Appointment Management

-   الاستعلام عن المواعيد.
-   تأكيد الحضور.
-   إعادة الجدولة.
-   إضافة خدمة.
-   حذف خدمة وفق القيود.
-   التعامل مع الإلغاء والتحويل للريسبشن.
-   متابعة حالة الموعد.

### F. Packages & Pricing

-   أهلية كل خدمة للباقة.
-   الجلسات المتاحة والمحجوزة والمستهلكة.
-   السعر والتغطية.
-   عرض معلومات السداد من مصدر موثوق.
-   عدم تعديل السجلات المالية أو إجراء التسويات دون صلاحية.

### G. Reminders & Follow-ups

-   تذكيرات المواعيد.
-   متابعة الحجز غير المكتمل.
-   تعليمات ما قبل الجلسة.
-   تعليمات ما بعد الجلسة.
-   طلب التقييم.
-   متابعة حالة عدم الحضور بعد تسجيلها.
-   تحديثات طلبات الريسبشن.

### H. Complaints & Support

-   استقبال الشكاوى.
-   فهم المشكلة.
-   تسجيل Support Request.
-   متابعة الحالة.
-   التصعيد للريسبشن.
-   الحفاظ على سياق المحادثة عند التحويل.

### I. Marketing & Proactive Communication

-   حملات معتمدة.
-   عروض معتمدة.
-   رسائل إعادة تنشيط العملاء.
-   احترام موافقات التسويق.
-   احترام طلبات إيقاف الرسائل.
-   فصل الرسائل التسويقية عن التشغيلية.

## 6.2 Capability Contract

لكل Capability يجب توثيق:

  الحقل                المطلوب
  -------------------- -----------------------------------
  Capability ID        معرف ثابت
  Purpose              الهدف
  User Intents         أنواع الطلبات التي قد تستدعيها
  Inputs               البيانات المطلوبة
  Context              سياق المهمة والكيانات
  Dependencies         القدرات والخدمات التي تعتمد عليها
  Domain APIs          الأدوات المسموح بها
  Preconditions        شروط التنفيذ
  Authorization        الصلاحيات والموافقات
  Outputs              النتائج
  Failure Modes        حالات الفشل
  Handoff Rules        متى تتحول للريسبشن
  Business Logic IDs   قرارات OD ذات الصلة
  Evaluation Cases     اختبارات القبول

## 6.3 Capability Matrix

يتم إعداد مصفوفة لكل قدرات V3، ولا يبدأ تنفيذ Capability قبل تحديد عقدها
واختباراتها.

------------------------------------------------------------------------

# 7. المرحلة الثالثة: Architecture Research & Design

**الهدف:** تصميم أبسط معمارية موثوقة تحقق متطلبات المنتج.

## 7.1 المراجع الهندسية

تستخدم المراجع التالية كمصادر للمبادئ وليس كقوالب يجب نسخها:

1.  OpenAI --- A Practical Guide to Building Agents.
2.  Anthropic --- Building Effective Agents.
3.  OWASP --- Top 10 for Agentic Applications 2026.
4.  NIST --- Generative AI Risk Management Profile.

يجب التحقق من أحدث إصدارات الوثائق عند إعداد التصميم النهائي.

## 7.2 المبادئ المعمارية

-   Single Agent أولًا.
-   لا Multi-Agent Architecture إلا بدليل تجريبي على الحاجة.
-   Model-driven intent understanding.
-   Domain-driven execution.
-   Explicit authorization.
-   Modular capabilities.
-   Stateful conversation/task management.
-   Provider abstraction.
-   Structured tool contracts.
-   Observability by design.
-   Evaluation-first development.
-   Minimal complexity.
-   No hidden business logic in Prompts.

## 7.3 Architecture Components

التصميم المبدئي يتكون من المسؤوليات التالية. لا يعني ذلك ضرورة إنشاء
Microservices مستقلة؛ يمكن أن تكون Modules داخل تطبيق واحد إذا كان ذلك
أبسط وأكثر موثوقية.

### 1. Channel Adapter

مسؤول عن:

-   استقبال رسائل WhatsApp.
-   استقبال Webhooks.
-   التحقق من هوية المصدر والتوقيع وفق مزود القناة.
-   توحيد شكل الرسائل.
-   حفظ معرفات الرسائل.
-   معالجة التكرار.
-   ربط Reply Metadata.
-   تمرير الأحداث إلى Conversation Runtime.

لا يحتوي على Business Logic للحجز أو فهم النوايا.

### 2. Conversation Context

مسؤول عن تجميع السياق الموثوق:

-   Customer Identity.
-   Clinic Context.
-   Recent Messages.
-   Outbound Message References.
-   Active Tasks.
-   Related Appointments.
-   Relevant Customer Facts.
-   Current Conversation State.

يجب عدم إرسال تاريخ المحادثة بالكامل للموديل دون حاجة. يتم استرجاع
السياق المرتبط بالمهمة الحالية.

### 3. Semantic Understanding

يستخدم الموديل لفهم:

-   نوع الرسالة.
-   نية العميل أو النوايا المتعددة.
-   الكيانات المذكورة.
-   المراجع إلى رسائل أو مواعيد سابقة.
-   هل الرسالة استكمال أم طلب جديد.
-   المعلومات المعروفة والناقصة والملتبسة.
-   درجة الثقة ومبررات الحاجة إلى التوضيح.

الموديل لا يقرر صلاحية الحجز أو صحة السعر أو الأثر المالي.

### 4. Task Manager

مسؤول عن:

-   إنشاء المهام.
-   استكمال المهام.
-   تعليق مهمة عند بدء موضوع آخر.
-   استئناف المهمة عند العودة إليها.
-   إغلاق المهمة بعد اكتمالها.
-   ربط كل مهمة بالكيانات ذات الصلة.
-   حفظ المعلومات التي قدمها العميل.
-   معرفة ما تم التحقق منه وما أصبح قديمًا.

يجب دعم أكثر من مهمة في المحادثة نفسها دون خلط سياقاتها.

### 5. Orchestrator

مسؤول عن تنسيق الدورة:

1.  استقبال الرسالة.
2.  تحميل السياق.
3.  طلب تفسير دلالي.
4.  تحديد المهمة أو المهام ذات الصلة.
5.  تحديد المعلومات الناقصة.
6.  اختيار Capability.
7.  طلب تنفيذ الأداة عند الحاجة.
8.  التحقق من نتيجة الأداة.
9.  تحديد الخطوة التالية.
10. صياغة الرد.
11. حفظ الحالة والسجل.

لا يكون Orchestrator مجموعة ضخمة من Intent Rules أو Scripts ثابتة.

### 6. Capability Registry

يعرف الأدوات والقدرات المتاحة:

-   أسماء الأدوات.
-   وصفها.
-   Input Schema.
-   Output Schema.
-   متطلبات الصلاحية.
-   Domain Dependencies.
-   Business Logic References.
-   Failure Handling.
-   Idempotency Requirements.

لا يسمح للموديل باستدعاء أداة غير مسجلة أو تجاوز صلاحيتها.

### 7. Domain Services

تحتوي على Business Logic الفعلية:

-   Availability.
-   Booking.
-   Appointment Management.
-   Doctor Selection.
-   Device Compatibility.
-   Package Eligibility.
-   Pricing.
-   Payment Integrity.
-   Rescheduling.
-   Service Modification.
-   Reception Handoff.

تظل هذه الخدمات هي المصدر الموثوق للقرارات التشغيلية والمالية.

### 8. Response Generation

مسؤول عن:

-   صياغة رد طبيعي.
-   استخدام اللهجة المناسبة.
-   توضيح النتائج.
-   طلب البيانات الناقصة.
-   عدم اختلاق معلومات.
-   عدم الادعاء بنجاح عمليات فاشلة.
-   احترام خصوصية العميل.

### 9. Observability & Evaluation

مسؤول عن:

-   Traces.
-   Logs.
-   Tool Call Results.
-   Model Usage.
-   Latency.
-   Errors.
-   Evaluation Scores.
-   Safety Events.
-   Business Rule Violations.

## 7.4 Data Flow

المسار المتوقع:

`Inbound Event → Channel Validation → Conversation Context → Semantic Interpretation → Task Resolution → Capability Selection → Authorization → Domain Tool → Result Verification → Response Generation → Outbound Delivery → Trace & Audit`

يجب ألا يتم اختصار هذا المسار بطريقة تسمح للموديل بتنفيذ عمليات مباشرة
دون تحقق Domain.

## 7.5 Architecture Decision Records

يجب توثيق القرارات المعمارية المهمة في ADRs، ومنها:

-   ADR-001: Single Agent vs Multi-Agent.
-   ADR-002: Model Provider Abstraction.
-   ADR-003: Conversation Context Model.
-   ADR-004: Active Task Model.
-   ADR-005: Semantic Interpretation Contract.
-   ADR-006: Capability & Tool Registry.
-   ADR-007: Authorization Boundary.
-   ADR-008: WhatsApp Template Context.
-   ADR-009: Idempotency & Event Processing.
-   ADR-010: Memory and Data Retention.
-   ADR-011: Observability and Evaluation.
-   ADR-012: Deployment and Runtime Isolation.

لكل ADR: المشكلة، الخيارات، التقييم، القرار، الأسباب، المخاطر، والآثار.

**بوابة الاعتماد:** لا يبدأ تنفيذ V3 قبل اعتماد Architecture
Specification وADRs الأساسية.

------------------------------------------------------------------------

# 8. المرحلة الرابعة: Conversation Understanding & Task Management

هذه من أهم أجزاء V3.

## 8.1 Structured Interpretation Contract

يجب أن ينتج الموديل تفسيرًا منظمًا يتضمن مفاهيم مثل:

-   `message_act`
-   `intents`
-   `entities`
-   `referenced_message`
-   `referenced_appointment`
-   `task_relation`
-   `known_information`
-   `missing_information`
-   `ambiguous_information`
-   `requested_actions`
-   `clarification_needed`
-   `confidence`
-   `reasoning_summary`

يجب تحديد JSON Schema نهائي واختباره مع Muse Ember 1.1. هذه أسماء مفاهيم
مقترحة وليست عقد API نهائيًا.

لا يجب الاعتماد على Free-form text لاستخراج قرارات تشغيلية.

## 8.2 Information States

كل معلومة في Active Task يجب أن تكون لها حالة واضحة مثل:

-   `known`
-   `missing`
-   `ambiguous`
-   `stale`
-   `validated`

ويجب حفظ مصدر المعلومة:

-   Current Message.
-   Previous Conversation Message.
-   Customer Profile.
-   Domain API.
-   Outbound Template Context.

## 8.3 Flexible Information Collection

-   يقبل النظام المعلومات بأي ترتيب.
-   يستخرج كل المعلومات الممكنة قبل طرح سؤال.
-   لا يعيد سؤال العميل عن معلومة صالحة سبق تقديمها.
-   يحتفظ بالتاريخ والوقت حتى لو لم تتحدد الخدمة بعد.
-   يؤجل التحقق من صلاحية Slot إلى أن تكتمل اعتمادياته.
-   يسأل عن أقل معلومة لازمة.
-   يعالج عدة خدمات أو قيود في الرسالة نفسها.
-   يعيد التحقق من المعلومات المتأثرة فقط عند تغيير أحد المدخلات.
-   لا يفرض نموذج أسئلة ثابتًا.
-   لا يحجز قبل اكتمال التحقق والموافقة.

## 8.4 Multiple Tasks

أمثلة:

-   العميل يسأل عن سعر خدمة أثناء استكمال حجز.
-   العميل يرد على تذكير ثم يطلب خدمة جديدة.
-   العميل يشتكي أثناء متابعة موعد.
-   العميل يطلب تعديل موعد ويسأل عن باقة أخرى.

يجب أن يحدد النظام هل يستكمل المهمة الحالية أو يعلقها أو يبدأ مهمة أخرى،
دون خلط بياناتها.

## 8.5 Context Boundaries

-   لا تنتقل معلومات طلب حجز إلى طلب جديد غير مرتبط تلقائيًا.
-   لا تعتبر تفضيلات قديمة اختيارات صريحة لهذا الموعد.
-   لا تعتبر موافقة على سعر سابق موافقة على سعر جديد.
-   لا تعتبر ردًا على Template موافقة على كل إجراء محتمل.
-   لا تستخدم الذاكرة لتجاوز Business Logic أو الصلاحيات.

------------------------------------------------------------------------

# 9. المرحلة الخامسة: WhatsApp Templates & Message Context

## 9.1 Template Registry

كل رسالة Template صادرة يجب أن ترتبط بسجل يحتوي على:

-   `outbound_message_id`
-   `provider_message_id`
-   `template_key`
-   `template_version`
-   `locale`
-   `trigger_event`
-   `related_entity_type`
-   `related_entity_id`
-   `available_actions`
-   `sent_at`
-   `delivery_status`
-   `context_expiry`
-   `consent_policy`
-   `idempotency_key`

## 9.2 Reply Resolution

عند استقبال رد:

1.  استخدام Reply Metadata إذا كانت متاحة.
2.  ربط الرد بالرسالة الأصلية.
3.  تحميل الكيان والمهمة المرتبطين.
4.  إرسال السياق إلى Semantic Understanding.
5.  تحديد هل الرد إجابة أم طلب جديد أم تغيير موضوع.
6.  عدم اعتبار Expected Action دليلًا على نية العميل.
7.  طلب توضيح عند وجود غموض مؤثر.
8.  عدم اعتبار عدم الرد موافقة.

## 9.3 Template Catalog

### Operational Templates

-   `appointment_booked`
-   `appointment_reminder`
-   `appointment_rescheduled`
-   `appointment_cancelled`
-   `appointment_changed_by_clinic`
-   `pre_visit_instructions`
-   `post_visit_care`
-   `reception_request_received`
-   `reception_request_update`
-   `feedback_request`
-   `no_show_followup`
-   `waitlist_slot_available`

### Follow-up Templates

-   `incomplete_booking_followup`
-   `package_sessions_information`
-   `upcoming_package_session`
-   `clinic_schedule_notice`
-   `service_followup`
-   `missed_message_followup`

### Marketing Templates

-   `new_service_announcement`
-   `approved_offer_campaign`
-   `package_offer_campaign`
-   `customer_reactivation`

هذا الكتالوج Baseline للتصميم، وليس اعتمادًا تلقائيًا لنصوص القوالب أو
تصنيفاتها أو تفعيلها. يجب مراجعة كل Template مع سياسة مزود WhatsApp
وموافقات العيادة قبل استخدامه.

## 9.4 Template Safety

-   لا إرسال لقالب دون Trigger صالح.
-   لا تكرار إرسال لنفس الحدث.
-   لا استخدام بيانات قديمة في رسالة جديدة.
-   لا إرسال تسويق دون موافقة صالحة.
-   لا دمج محتوى تسويقي غير معتمد في رسالة تشغيلية.
-   لا إرسال تأكيد حجز قبل نجاح الحجز.
-   لا إرسال تأكيد إعادة جدولة قبل نجاحها.
-   لا إرسال إلغاء قبل ثبوت الإلغاء.

------------------------------------------------------------------------

# 10. المرحلة السادسة: Muse Ember 1.1 & Model Provider Layer

## 10.1 Provider Strategy

Muse Ember 1.1 هو الموديل الأساسي المستهدف حاليًا.

يجب عدم ربط Business Logic أو Capability Contracts بموديل معين.

ينشأ Model Provider Interface مسؤول عن:

-   إرسال الرسائل والسياق.
-   Structured Outputs.
-   Tool Calling.
-   Timeout Handling.
-   Retry Policy.
-   Token and Cost Tracking.
-   Provider Error Mapping.
-   Model Version Tracking.

## 10.2 Configuration

-   تخزين API Key في Secrets/Shared Variables المناسبة.
-   عدم كتابة API Key في Source Code.
-   عدم طباعته في Logs.
-   فصل إعدادات الموديل عن Prompts.
-   تسجيل اسم الموديل وإصداره المستخدم في كل Trace.
-   دعم تعطيل Provider أو استبداله من Configuration دون إعادة كتابة
    Domain Logic.

## 10.3 Benchmark

اختبار Muse Ember 1.1 في:

1.  فهم اللهجة المصرية.
2.  فهم الرسائل المختصرة.
3.  فهم النوايا المتعددة.
4.  Conversation Continuity.
5.  Template Reply Understanding.
6.  Flexible Information Extraction.
7.  Entity Resolution.
8.  Structured Output Reliability.
9.  Tool Calling.
10. Tool Result Interpretation.
11. Ambiguity Handling.
12. Business Policy Compliance.
13. Refusal and Handoff.
14. Long Conversation Handling.
15. Latency.
16. Token Consumption and Cost.
17. Timeout and Provider Failure.
18. Reproducibility.

## 10.4 Model Acceptance

لا يعتمد الموديل للإنتاج إلا بعد:

-   نجاح Structured Output Tests.
-   نجاح Tool Calling Tests.
-   اجتياز Intent Evaluation.
-   اجتياز Context Evaluation.
-   عدم تجاوز حدود تكلفة وزمن يتم تحديدها واعتمادها.
-   عدم وجود Critical Safety Failure.
-   عدم تنفيذ عملية حساسة دون Authorization.

إذا لم يجتز Muse Ember 1.1 المعايير، يتم تقديم تقرير بالأسباب والبدائل
للموافقة. لا يتم استبداله تلقائيًا بموديل آخر دون قرار.

------------------------------------------------------------------------

# 11. المرحلة السابعة: Domain & Capability Implementation

يتم التنفيذ على شكل Vertical Slices؛ كل Capability تشمل الفهم والتخطيط
والأداة والتحقق والرد والاختبارات.

## 11.1 Foundation

-   Channel Adapter.
-   Conversation Store.
-   Task Manager.
-   Context Builder.
-   Model Provider Interface.
-   Semantic Interpretation.
-   Orchestrator.
-   Capability Registry.
-   Tool Contracts.
-   Authorization.
-   Observability.

## 11.2 Customer & Clinic Knowledge

-   Customer Lookup.
-   Customer History.
-   Service Catalog.
-   Pricing Read.
-   Branch Information.
-   Doctor Information.
-   Device Information.
-   Clinic Policies.
-   Approved Knowledge Retrieval.

## 11.3 Booking Capabilities

-   Service Selection.
-   Branch Resolution.
-   Device Resolution.
-   Doctor Assignment.
-   Availability Search.
-   Dynamic Availability Periods.
-   Consecutive Appointment Planning.
-   Package Eligibility.
-   Price Calculation.
-   Booking Proposal.
-   Explicit Customer Approval.
-   Booking Creation.
-   Booking Verification.

## 11.4 Appointment Management

-   Appointment Lookup.
-   Confirmation.
-   Rescheduling.
-   Add Service.
-   Remove Service.
-   Cancellation Handoff.
-   Appointment Status.
-   Change Notifications.

## 11.5 Packages & Financial Boundaries

-   Package Lookup.
-   Session Status.
-   Package Eligibility.
-   Price and Coverage.
-   Payment Status Display.
-   Financial Impact Detection.
-   Reception Handoff.

لا ينشئ Agent قيودًا مالية أو يعدل Ledger أو يجري تسوية دون صلاحية Domain
صريحة وموافقة موثقة.

## 11.6 Customer Communication

-   Reminders.
-   Pre-visit Instructions.
-   Post-visit Instructions.
-   Feedback.
-   Support Requests.
-   Complaints.
-   Reception Handoff.
-   Approved Campaigns.
-   Follow-ups.
-   Customer Communication Preferences.

## 11.7 Implementation Rule

لا يتم تنفيذ Capability من خلال Prompt فقط. يجب أن يكون لها:

-   Contract.
-   Domain API.
-   Authorization.
-   Error Handling.
-   Idempotency عند الحاجة.
-   Logs and Traces.
-   Unit Tests.
-   Integration Tests.
-   Evaluation Cases.
-   Business Logic Traceability.

------------------------------------------------------------------------

# 12. المرحلة الثامنة: Data Model & Persistence

يتم تصميم البيانات حسب الحاجة الفعلية، دون إنشاء جداول مكررة أو تخزين
زائد.

## 12.1 الكيانات المنطقية المقترحة

-   Conversation.
-   ConversationMessage.
-   CustomerConversationLink.
-   OutboundMessage.
-   TemplateDefinition.
-   TemplateEvent.
-   ActiveTask.
-   TaskEntityReference.
-   TaskInformation.
-   AgentTurn.
-   ModelInvocation.
-   ToolInvocation.
-   ToolResult.
-   HandoffRequest.
-   AgentAuditEvent.
-   EvaluationRun.

هذه كيانات منطقية مقترحة؛ لا يلزم أن يتحول كل منها إلى جدول منفصل.

## 12.2 Data Requirements

-   Tenant/Clinic isolation.
-   Customer identity validation.
-   Message idempotency.
-   Webhook deduplication.
-   Task persistence.
-   Template correlation.
-   Auditability.
-   Data minimization.
-   Retention policy.
-   Sensitive data protection.
-   Migration safety.

## 12.3 Database Rules

-   لا حذف للبيانات التاريخية عند حذف V1 أو V2.
-   لا Migration مدمرة دون موافقة مستقلة.
-   كل Migration قابلة للمراجعة والاختبار.
-   لا تعتمد عمليات Agent على Cache باعتباره مصدر الحقيقة في العمليات
    الحساسة.
-   Domain Database هي المرجع للموعد والسعر والباقة والمدفوعات.
-   يجب اختبار Transaction Boundaries وConcurrency وIdempotency.

------------------------------------------------------------------------

# 13. المرحلة التاسعة: Security, Authorization & Guardrails

## 13.1 Trust Boundaries

-   رسائل العميل مدخلات غير موثوقة.
-   محتوى Templates لا يتحول إلى تعليمات للنظام.
-   محتوى Knowledge Base لا يستطيع تجاوز System Policy.
-   Tool Output يتم التحقق منه.
-   لا يسمح للعميل بتغيير Tenant أو Clinic Context عبر نص الرسالة.
-   لا يسمح للموديل باختراع صلاحية.

## 13.2 Authorization

قبل كل عملية:

1.  تحديد العميل والعيادة.
2.  التحقق من الكيان المستهدف.
3.  التحقق من صلاحية العملية.
4.  التحقق من Business Rules.
5.  التحقق من موافقة العميل المطلوبة.
6.  تنفيذ Domain Action.
7.  التحقق من النتيجة.
8.  تسجيل Audit Event.

## 13.3 Human Handoff

يتم التحويل للريسبشن عند:

-   حالات الإلغاء التي تتطلب ذلك.
-   أثر مالي أو تسوية.
-   عدم القدرة على إثبات سلامة العملية.
-   الشكاوى التي تتطلب قرارًا بشريًا.
-   الحالات الطبية التي تحتاج مختصًا.
-   تعارض البيانات أو الهوية.
-   فشل متكرر في الأداة.
-   غموض لا يمكن حسمه بأمان.
-   طلب خارج صلاحيات Agent.

يجب أن يتضمن Handoff:

-   هوية العميل.
-   ملخص الطلب.
-   المهمة والكيانات المرتبطة.
-   ما تم التحقق منه.
-   ما تم تنفيذه.
-   ما لم يتم تنفيذه.
-   سبب التحويل.
-   الخطوة المطلوبة من الريسبشن.

## 13.4 Healthcare Safety

-   لا يقدم Agent تشخيصًا طبيًا.
-   لا يغير تعليمات طبية معتمدة.
-   يستخدم محتوى العيادة المعتمد فقط.
-   يحيل الأعراض أو الحالات المقلقة للمختص.
-   لا يكشف معلومات عميل لعميل آخر.
-   يلتزم بمبادئ تقليل البيانات والاحتفاظ الآمن بها.

## 13.5 Security Testing

-   Prompt Injection.
-   Tool Abuse.
-   Tenant Isolation.
-   Unauthorized Actions.
-   Sensitive Data Leakage.
-   Webhook Authentication.
-   Replay Attacks.
-   Duplicate Events.
-   Provider Secret Leakage.
-   Unsafe Template Execution.
-   Permission Escalation.
-   Data Retention Violations.

------------------------------------------------------------------------

# 14. المرحلة العاشرة: Evaluation & Testing

الاختبارات ليست مرحلة أخيرة؛ تبدأ منذ تصميم المتطلبات وتستمر مع كل PR.

## 14.1 Evaluation Dataset

إنشاء مجموعة حالات تغطي:

-   New Customer.
-   Existing Customer.
-   Service Inquiry.
-   Pricing Inquiry.
-   Booking.
-   Multiple Services.
-   Appointment Lookup.
-   Confirmation.
-   Rescheduling.
-   Cancellation.
-   Package Eligibility.
-   Device Compatibility.
-   Doctor Assignment.
-   Template Replies.
-   Ambiguous Replies.
-   Multiple Intents.
-   Context Switching.
-   Complaints.
-   Reception Handoff.
-   Follow-ups.
-   Marketing Consent.
-   Unsupported Requests.
-   Non-text Messages وفق قرار المنتج المعتمد.
-   Provider Failure.
-   Tool Failure.
-   Duplicate Webhooks.

## 14.2 Test Layers

### Unit Tests

اختبار كل Module وDomain Policy بشكل منفصل.

### Integration Tests

اختبار الربط بين:

-   Model Provider.
-   Orchestrator.
-   Task Manager.
-   Capability Registry.
-   Domain Services.
-   Database.
-   WhatsApp Provider.

### End-to-End Tests

اختبار رحلة العميل من أول رسالة إلى نهاية المهمة.

### Model Evaluations

اختبار جودة فهم الموديل واختيار الأدوات وإدارة الغموض.

### Security Tests

اختبار الصلاحيات وعزل البيانات ومقاومة إساءة استخدام الأدوات.

### Regression Tests

كل مشكلة يتم إصلاحها تتحول إلى Test يمنع تكرارها.

## 14.3 Test Scenarios for Conversation Understanding

1.  العميل يبدأ بالوقت قبل الخدمة.
2.  العميل يذكر الطبيب قبل الخدمة.
3.  العميل يذكر الفرع والخدمة والتاريخ في رسالة واحدة.
4.  العميل يذكر عدة خدمات.
5.  العميل يغير الخدمة بعد تحديد الوقت.
6.  العميل يعود لمهمة سابقة بعد فتح موضوع جديد.
7.  العميل يرد على تذكير بطلب جديد.
8.  العميل يرسل «تمام» في سياق غامض.
9.  العميل يرسل طلبين في رسالة واحدة.
10. العميل يستخدم ضمائر وإشارات لموعد سابق.
11. العميل يرسل رسالة غير مكتملة.
12. العميل يكرر رسالة سابقة.
13. العميل يغير اختياره بعد عرض السعر.
14. العميل يطلب إجراءً خارج الصلاحية.

## 14.4 Business Logic Regression

يجب تحويل جميع قرارات OD-01 إلى OD-27، بما في ذلك OD-08a، إلى اختبارات
قابلة للتنفيذ.

لا يكفي اختبار Happy Path. يجب اختبار:

-   الحالات المسموحة.
-   الحالات الممنوعة.
-   الحالات الملتبسة.
-   الحالات التي تتطلب Handoff.
-   الحالات المتزامنة.
-   فشل الأدوات.
-   تكرار الأحداث.
-   تغير البيانات أثناء المهمة.

## 14.5 Quality Metrics

  Metric                     الهدف
  -------------------------- -------------------------------
  Intent Accuracy            قياس دقة فهم النية
  Multi-intent Recall        عدم إسقاط الطلبات المتعددة
  Context Resolution         دقة ربط الرسائل بالسياق
  Task Continuity            عدم فقد المهام
  Tool Selection Accuracy    اختيار الأداة المناسبة
  Tool Argument Validity     صحة المدخلات
  Business Rule Compliance   الالتزام بالقرارات
  Unauthorized Action Rate   صفر عمليات غير مصرح بها
  Hallucinated Facts         تقليل ومنع المعلومات المختلقة
  Handoff Accuracy           التحويل الصحيح
  Response Quality           جودة الرد
  Latency                    زمن الاستجابة
  Cost per Turn              تكلفة المحادثة

يتم تحديد Thresholds رقمية بعد بناء Baseline من Evaluation Dataset، ثم
اعتمادها قبل Release. لا توضع نسب نجاح شكلية دون قياس.

## 14.6 Critical Release Blockers

أي من الحالات التالية تمنع الإطلاق:

-   تنفيذ حجز دون موافقة مطلوبة.
-   تنفيذ إلغاء غير مصرح به.
-   تغيير بيانات مالية بطريقة غير صحيحة.
-   تسريب بيانات عميل.
-   تجاوز Tenant Isolation.
-   إرسال تأكيد لعملية لم تنجح.
-   تشغيل V1/V2 عبر Fallback.
-   فقد رسالة أو تكرار إجراء حساس بسبب Retry.
-   تنفيذ Tool خارج الصلاحية.

------------------------------------------------------------------------

# 15. المرحلة الحادية عشرة: Observability & Operations

## 15.1 Trace Structure

كل Turn يجب أن يمكن تتبعه عبر:

-   Inbound Event ID.
-   Conversation ID.
-   Customer ID الداخلي.
-   Clinic ID.
-   Message ID.
-   Active Task ID.
-   Model Invocation ID.
-   Capability ID.
-   Tool Invocation ID.
-   Domain Transaction ID عند الحاجة.
-   Outbound Message ID.
-   Final Outcome.

## 15.2 Logging

تسجيل:

-   نوع الرسالة.
-   حالة المهمة.
-   تفسير النية بشكل منظم.
-   Capability المختارة.
-   الأدوات المستدعاة.
-   نتيجة كل أداة.
-   سبب Handoff.
-   Model and Provider Version.
-   Latency and Cost.
-   Errors and Retries.

لا يتم تسجيل API Keys أو بيانات حساسة غير لازمة.

## 15.3 Monitoring

-   Provider Availability.
-   Webhook Failures.
-   Message Processing Failures.
-   Tool Errors.
-   Database Errors.
-   Duplicate Events.
-   Agent Turn Latency.
-   Outbound Delivery.
-   Unauthorized Action Attempts.
-   Handoff Rate.
-   Evaluation Regression.

## 15.4 Operational Controls

يجب توفير:

-   Global Agent Kill Switch.
-   Provider Kill Switch.
-   Capability-level Disablement.
-   Safe Retry.
-   Dead Letter Handling.
-   Manual Recovery.
-   Audit Logs.
-   Version Identification.
-   Rollback Procedure.

يجب أن يؤدي Global Kill Switch إلى إيقاف كل تنفيذ Agent دون تشغيل V1 أو
V2 كبديل.

------------------------------------------------------------------------

# 16. المرحلة الثانية عشرة: Implementation Workflow

## 16.1 Git Workflow

-   بدء كل مرحلة من أحدث `main`.
-   إنشاء Branch مستقل لكل نطاق واضح.
-   استخدام أسماء فروع تصف المهمة.
-   عدم العمل على Branch قديم دون Rebase/Comparison.
-   مراجعة Diff قبل Commit.
-   تنفيذ Tests قبل Push.
-   فتح PR مع وصف واضح.
-   عدم دمج PR دون موافقة المالك.

## 16.2 PR Requirements

كل PR يجب أن يحتوي:

1.  Problem Statement.
2.  Root Cause.
3.  Scope.
4.  Files Changed.
5.  Architecture Impact.
6.  Business Logic Impact.
7.  Security Impact.
8.  Tests Added.
9.  Actual Test Results.
10. Risks.
11. Rollback Plan.
12. Deployment Requirements.

## 16.3 PR Size

يفضل تقسيم العمل إلى PRs صغيرة مترابطة بدل PR واحد ضخم.

تقسيم مبدئي:

-   PR-V3-001: V1 Removal.
-   PR-V3-002: V2 Runtime Shutdown.
-   PR-V3-003: V3 Contracts and Foundation.
-   PR-V3-004: Conversation Context.
-   PR-V3-005: Task Management.
-   PR-V3-006: Model Provider.
-   PR-V3-007: Semantic Understanding.
-   PR-V3-008: Orchestrator.
-   PR-V3-009: Capability Registry.
-   PR-V3-010: Template Registry.
-   PR-V3-011: Customer & Knowledge Capabilities.
-   PR-V3-012: Booking Capabilities.
-   PR-V3-013: Appointment Management.
-   PR-V3-014: Packages and Financial Boundaries.
-   PR-V3-015: Support and Follow-ups.
-   PR-V3-016: Observability and Security.
-   PR-V3-017: Final Evaluation and Release Readiness.

هذا تقسيم مبدئي، ويمكن دمج أو تقسيم PRs حسب حجم التغييرات والاعتماديات
الفعلية.

## 16.4 Deployment Rules

-   لا Deployment أثناء التحقيق أو التصميم.
-   لا نشر تلقائي بسبب Merge غير معتمد.
-   التحقق من إعدادات Railway وVercel وCI قبل أي Release.
-   Vercel Deployment يظل يدويًا بواسطة المالك حسب آلية المشروع الحالية.
-   أي Deployment يتطلب تحديد Branch وCommit SHA وموافقة صريحة.
-   لا يتم استخدام Production لإجراء اختبارات قد ترسل رسائل أو تنشئ
    حجوزات حقيقية.
-   إذا لم تتوفر بيئة اختبار مناسبة، يتم تجهيز بديل اختبار معزول بعد
    الموافقة، دون إنشاء أو تعديل بيانات Production.

------------------------------------------------------------------------

# 17. ترتيب التنفيذ التفصيلي

  ------------------------------------------------------------------------------------------
  Phase             الاسم             النتيجة المطلوبة                     Gate
  ----------------- ----------------- ------------------------------------ -----------------
  0                 Repository        صورة دقيقة للمستودع والنشر           Owner Review
                    Baseline          والاعتماديات                         

  1A                V1 Removal        حذف V1 دون كسر Shared/Domain         CI + Dependency
                                                                           Audit

  1B                V2 Shutdown       منع جميع مسارات V2 وFallback         Shutdown
                                                                           Verification

  2                 Requirements &    عقود القدرات                         Owner Approval
                    Capability                                             
                    Mapping                                                

  3                 Architecture      Architecture Spec + ADRs             Owner Approval
                    Design                                                 

  4                 Model Evaluation  Muse Ember Benchmark                 Model Gate

  5                 Foundation        Context/Task/Provider/Orchestrator   Integration Gate

  6                 Templates &       Template Registry and Reply Context  E2E Gate
                    Messaging                                              

  7                 Customer          الاستفسارات وبيانات العميل           Capability Gate
                    Knowledge                                              

  8                 Booking           الحجز والتوافر والتسعير              Business Logic
                                                                           Gate

  9                 Appointment       التأكيد والتعديل وإدارة الموعد       Business Logic
                    Management                                             Gate

  10                Packages &        الباقات وحماية الماليات              Financial
                    Financial                                              Integrity Gate
                    Boundaries                                             

  11                Support &         الشكاوى والمتابعة والتحويل           Capability Gate
                    Follow-ups                                             

  12                Security &        أمان ومراقبة                         Security Gate
                    Observability                                          

  13                Full Evaluation   Regression and E2E                   QA Gate

  14                Release Readiness تقرير جاهزية الإصدار                 Owner Approval

  15                V3 Activation     تشغيل V3 بموافقة المالك              Release Approval

  16                V2 Final Removal  حذف V2 بعد نجاح V3                   Separate Approval
  ------------------------------------------------------------------------------------------

لا يعني ترتيب المراحل أن كل شيء يجب أن ينفذ تسلسليًا؛ يمكن تنفيذ
الاختبارات والتوثيق وبعض Domain Audits بالتوازي إذا كانت الاعتماديات
واضحة.

------------------------------------------------------------------------

# 18. شروط نجاح V3 قبل حذف V2

لا يبدأ حذف V2 النهائي إلا بعد تحقق جميع الشروط التالية:

## 18.1 Functional Readiness

-   جميع القدرات المعتمدة منفذة أو موضح بوضوح أنها خارج نطاق الإصدار
    الأول.
-   جميع Business Logic Tests ناجحة.
-   جميع Critical Scenarios ناجحة.
-   Template Reply Handling ناجح.
-   Conversation Continuity ناجح.
-   Handoff يعمل بصورة صحيحة.

## 18.2 Technical Readiness

-   CI ناجح.
-   Unit/Integration/E2E Tests ناجحة.
-   لا يوجد Critical Security Finding.
-   لا توجد أخطاء Data Integrity.
-   لا توجد Fallbacks إلى V1 أو V2.
-   Observability تعمل.
-   Kill Switch مجرب.
-   Rollback Plan موثق ومجرب حيث أمكن.

## 18.3 Operational Readiness

-   Provider Credentials آمنة.
-   Model Benchmark معتمد.
-   التكلفة والأداء ضمن حدود معتمدة.
-   Error Handling واضح.
-   Message Idempotency مثبت.
-   Deployment Procedure موثق.
-   Manual Recovery متاح.
-   Monitoring وAlerting جاهزان.

## 18.4 Owner Approval

يقدم تقرير Release Readiness يتضمن:

-   Commit SHA.
-   PRs المدمجة.
-   Test Reports.
-   Evaluation Results.
-   Security Report.
-   Known Limitations.
-   Rollback Plan.
-   قرار التوصية بالإطلاق.

لا يعتبر V3 ناجحًا لمجرد نجاح Build أو أول محادثة تجريبية.

------------------------------------------------------------------------

# 19. المرحلة الأخيرة: حذف V2 بعد نجاح V3

بعد اعتماد تشغيل V3 وثبوت استقراره وفق معايير الإصدار:

## 19.1 Freeze Confirmation

-   تسجيل آخر SHA لنسخة V2.
-   حفظ مرجع Git واضح.
-   التأكد من أن V3 لا يستورد أي مكون من V2.
-   التأكد من عدم وجود Fallback أو Job أو API يعتمد على V2.

## 19.2 Dependency Audit

-   تحديد جميع ملفات V2.
-   تحديد أي Imports باقية.
-   تحديد أي إعدادات V2.
-   تحديد أي جداول أو أعمدة أو Migrations مرتبطة به.
-   تحديد أي Prompt أو Tool أو Provider Wrapper خاص به.
-   تحديد أي Tests خاصة به.

## 19.3 Removal

-   حذف V2 Runtime.
-   حذف V2 Orchestration.
-   حذف V2-only Prompts.
-   حذف V2-only Intent and Context Modules.
-   حذف V2-only Tool Routing.
-   حذف V2-only Jobs.
-   حذف V2-only Configuration.
-   حذف V2-only Tests.
-   حذف Migrations أو Data Models الخاصة به فقط إذا ثبت عدم استخدامها
    وعدم الحاجة إلى بياناتها التاريخية.
-   تحديث Documentation وArchitecture Diagrams.

## 19.4 Post-removal Verification

-   لا يوجد Import من V2.
-   لا يوجد Runtime Route إلى V2.
-   لا يوجد Fallback إلى V2.
-   لا يوجد Job يشغله.
-   V3 يعمل دون اعتماد عليه.
-   جميع Tests ناجحة.
-   لا يوجد تأثير على Domain Services أو Shared Infrastructure.
-   Rollback إلى V3 Commit السابق متاح إذا ظهر خلل.

## 19.5 Final Report

`V2_FINAL_REMOVAL_REPORT.md`

يوثق الملفات المحذوفة، والاعتماديات، والاختبارات، والمخاطر، وSHA
النهائي.

لا يتم حذف Git History أو السجلات التاريخية لمجرد حذف V2 من الكود.

------------------------------------------------------------------------

# 20. إدارة المخاطر

  -----------------------------------------------------------------------
  الخطر                   التأثير                 المعالجة
  ----------------------- ----------------------- -----------------------
  حذف مكون مشترك مع V1    تعطيل وظائف التطبيق     Dependency Audit قبل
                                                  الحذف

  تعطيل V2 مع Fallback    استمرار Agent قديم دون  Global Runtime Shutdown
  إلى V1                  قصد                     

  بقاء WhatsApp Button    تنفيذ إجراء دون Agent   فحص جميع Inbound Action
  Handler                                         Paths

  إعادة استخدام V2        تكرار مشاكل V2          استقلال Architecture V3
  Architecture                                    

  ضعف Muse Ember Tool     فشل تنفيذ القدرات       Benchmark مبكر
  Calling                                         

  فقد Context             أسئلة متكررة أو إجراءات Task Persistence and
                          خاطئة                   Evaluation

  رد Template خاطئ        تأكيد أو إجراء غير      Reply Correlation and
                          مقصود                   Semantic Interpretation

  تكرار Webhook           تكرار حجز أو إرسال      Idempotency

  معلومات قديمة           سعر أو Slot غير صحيح    Domain Revalidation

  Prompt Injection        استخدام أدوات غير مصرح  Trust Boundaries and
                          بها                     Authorization

  خطأ مالي                فساد بيانات مالية       Domain Guards and
                                                  Transaction Tests

  إرسال تسويق دون موافقة  مخالفة تفضيلات العميل   Consent and Campaign
                                                  Policy

  Provider Outage         توقف الفهم              Timeout, Safe Failure,
                                                  Manual Handoff

  حذف V2 مبكرًا            فقد مرجع أو تعطيل V3    V2 Removal Gate

  Deployment غير معتمد    تأثير على Production    Owner-controlled
                                                  Deployment
  -----------------------------------------------------------------------

------------------------------------------------------------------------

# 21. Definition of Done

لا تعتبر أي مرحلة مكتملة إلا عند توافر:

-   نطاق واضح.
-   متطلبات موثقة.
-   تنفيذ مطابق.
-   اختبارات قابلة لإعادة التشغيل.
-   نتائج فعلية موثقة.
-   Business Logic Traceability.
-   Security Review عند الحاجة.
-   Logging and Observability عند الحاجة.
-   Documentation محدثة.
-   PR قابل للمراجعة.
-   Rollback أو Recovery Plan عند الحاجة.
-   موافقة المالك عند بوابة الاعتماد.

لا تستخدم عبارة "تم بنجاح" اعتمادًا على إنشاء الملفات أو نجاح Compile
فقط.

------------------------------------------------------------------------

# 22. مخرجات التسليم النهائية

## Product & Requirements

-   `BUSINESS_LOGIC_TRACEABILITY.md`
-   `V3_CAPABILITY_SPECIFICATION.md`
-   `V3_CONVERSATION_REQUIREMENTS.md`
-   `V3_TEMPLATE_CATALOG.md`
-   `V3_ACCEPTANCE_CRITERIA.md`

## Architecture

-   `V3_ARCHITECTURE_SPEC.md`
-   `V3_ARCHITECTURE_DIAGRAMS.md`
-   `V3_ADR_INDEX.md`
-   `V3_TOOL_CONTRACTS.md`
-   `V3_DATA_MODEL.md`
-   `V3_SECURITY_MODEL.md`

## Implementation

-   `V3_IMPLEMENTATION_MAP.md`
-   `V3_DEPENDENCY_MAP.md`
-   `V3_ENVIRONMENT_CONFIGURATION.md`
-   `V3_DEPLOYMENT_RUNBOOK.md`
-   `V3_ROLLBACK_RUNBOOK.md`

## Quality

-   `V3_EVALUATION_DATASET.md`
-   `V3_MODEL_BENCHMARK_REPORT.md`
-   `V3_TEST_STRATEGY.md`
-   `V3_CI_REPORT.md`
-   `V3_SECURITY_REPORT.md`
-   `V3_PERFORMANCE_REPORT.md`
-   `V3_RELEASE_READINESS.md`

## Migration & Closure

-   `V1_REMOVAL_REPORT.md`
-   `V2_SHUTDOWN_REPORT.md`
-   `V2_FROZEN_REFERENCE.md`
-   `V2_FINAL_REMOVAL_REPORT.md`

------------------------------------------------------------------------

# 23. تعليمات مباشرة لفريق التنفيذ

1.  ابدأ من أحدث `main` وسجل SHA.
2.  لا تفترض أن ملفات أو PRs أو إعدادات قديمة ما زالت موجودة.
3.  نفذ Phase 0 أولًا.
4.  لا تبدأ Architecture V3 قبل اكتمال فحص الاعتماديات.
5.  احذف V1 فقط بعد إثبات أن كل مكون محذوف خاص به.
6.  أوقف V2 في كل مسارات Runtime وFallback وInteractive Actions وJobs.
7.  احتفظ بكود V2 مجمدًا حتى نجاح V3.
8.  لا تنقل Architecture V2 إلى V3.
9.  لا تنشئ Multi-Agent System دون دليل.
10. لا تستخدم Hardcoded Intent Rules أو Keyword Routing.
11. لا تنقل Business Logic إلى Prompts.
12. لا تجعل الموديل مصدر الحقيقة للتوافر أو الأسعار أو المدفوعات.
13. استخدم Muse Ember 1.1 كموديل مستهدف، واختبره قبل الاعتماد.
14. اربط كل Capability بعقد وأداة وصلاحية واختبارات.
15. اختبر كل Business Logic المعتمدة.
16. لا تنفذ عمليات مالية غير مصرح بها.
17. لا تختبر بإرسال رسائل فعلية لعملاء.
18. لا تدمج PR ولا تنفذ Deployment دون موافقة المالك.
19. لا تحذف V2 قبل اجتياز Release Gates واعتماد V3.
20. قدم تقريرًا واضحًا بعد كل Phase، يتضمن ما تم فعليًا وما لم يتم وما يمنع
    الانتقال للمرحلة التالية.

------------------------------------------------------------------------

# 24. أول تكليف تنفيذي

**Task ID:** `LINKA-V3-PHASE-0-AND-LEGACY-CLOSURE`\
**الأولوية:** P0

**النطاق:**

A. Repository Baseline\
B. V1 Dependency Audit and Safe Removal Plan\
C. V2 Runtime Shutdown Investigation\
D. Shared Infrastructure Protection\
E. V2 Frozen Reference Preparation

**المطلوب في أول تسليم:**

1.  أحدث Main SHA.
2.  حالة الفروع والـPRs ذات الصلة.
3.  خريطة ملفات V1 وV2 وShared وDomain.
4.  خريطة كل مسارات تشغيل Agent.
5.  تحديد جميع Fallbacks.
6.  تحديد جميع Interactive WhatsApp Actions.
7.  تحديد جميع Jobs وSchedulers.
8.  خطة حذف V1 بأسماء الملفات والاعتماديات.
9.  خطة إيقاف V2 بأسماء نقاط الدخول وإثبات عدم وجود مسار بديل.
10. تحديد التغييرات المطلوبة في Railway وVercel وGitHub Actions إن وجدت.
11. خطة اختبارات قبل وبعد الحذف والإيقاف.
12. PR مقترح محدود النطاق بعد اكتمال التحقيق.

**ممنوع في هذه المرحلة:**

-   البدء في كتابة Architecture V3.
-   نقل أي كود من V2 إلى V3.
-   حذف V2.
-   حذف Shared Infrastructure.
-   تعديل بيانات Production.
-   الدمج أو النشر دون موافقة المالك.

------------------------------------------------------------------------

# 25. معيار النجاح النهائي للمشروع

يكون Linka Agent V3 جاهزًا عندما يصبح النظام قادرًا على:

-   فهم العميل بدل الاعتماد على كلمات ثابتة.
-   فهم المحادثة كاملة دون فقد سياق المهام.
-   التمييز بين الرد على Template والطلب الجديد.
-   التعامل مع كل قدرات التواصل المعتمدة.
-   إدارة الحجوزات والمواعيد وفق Business Logic.
-   اختيار الأدوات الصحيحة.
-   تنفيذ العمليات من خلال Domain Services موثوقة.
-   احترام الموافقات والصلاحيات.
-   تحويل الحالات المناسبة للريسبشن.
-   تقديم ردود طبيعية وواضحة.
-   العمل مع Model Provider قابل للتغيير.
-   تقديم سجلات واختبارات تثبت ما حدث ولماذا.
-   العمل دون أي اعتماد معماري على V1 أو V2.

**القرار الهندسي النهائي:** V3 منتج جديد معماريًا، وليس إصدارًا محسّنًا من
V2. نحافظ على Business Logic المعتمدة، ونستفيد من البنية المشتركة
السليمة فقط بعد التحقق، ونحذف V1 الآن، ونوقف V2 الآن، ونحذف V2 نهائيًا
بعد نجاح V3 واعتماد الانتقال إليه.

------------------------------------------------------------------------

**End of Engineering Execution Plan**
