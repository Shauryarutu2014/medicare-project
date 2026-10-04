"""Seed content for the education-only wellness area."""

WELLNESS_CATEGORIES = [
    ("Ayurveda", "ayurveda", "🌿"),
    ("Panchakarma", "panchakarma", "🧘"),
    ("Nutrition", "nutrition", "🥗"),
    ("Yoga", "yoga", "🧘"),
    ("Hydration", "hydration", "💧"),
    ("Sleep", "sleep", "😴"),
    ("Physical Activity", "physical-activity", "🏃"),
    ("Mental Wellbeing", "mental-wellbeing", "🧠"),
    ("General Health Awareness", "health-awareness", "🩺"),
]

HERBS = [
    {
        "name": "Ashwagandha",
        "icon": "🌱",
        "description": "A plant discussed in traditional Ayurvedic literature.",
        "traditional": "Traditionally discussed in relation to general wellbeing and daily routines; this is not evidence of a treatment effect.",
        "forms": "Commonly discussed as a dried plant ingredient or in prepared products.",
        "safety": "Products can vary and may interact with medicines or be unsuitable for some people.",
    },
    {
        "name": "Turmeric",
        "icon": "🌼",
        "description": "A familiar culinary spice with a long history in South Asian food traditions.",
        "traditional": "Discussed in culinary and traditional contexts; food use is different from medicinal use.",
        "forms": "Fresh or dried culinary spice and prepared products.",
        "safety": "Concentrated products may not be suitable for everyone and can interact with medicines.",
    },
    {
        "name": "Tulsi",
        "icon": "🍃",
        "description": "A culturally significant aromatic plant found in South Asian traditions.",
        "traditional": "Traditionally valued in household and wellness practices; descriptions are not medical advice.",
        "forms": "Leaves, infusions, and prepared products are commonly discussed.",
        "safety": "Ask a qualified professional before medicinal use, especially during pregnancy or with medicines.",
    },
    {
        "name": "Amla",
        "icon": "🍈",
        "description": "A fruit used in food and discussed in traditional Ayurvedic sources.",
        "traditional": "Traditional descriptions include food and general wellbeing contexts, without guaranteeing health outcomes.",
        "forms": "Fresh fruit, dried preparations, and food products.",
        "safety": "Consider allergies, product quality, and possible interactions before using concentrated products.",
    },
    {
        "name": "Ginger",
        "icon": "🫚",
        "description": "A widely used food ingredient across many cuisines.",
        "traditional": "Discussed as a culinary ingredient and in traditional food practices.",
        "forms": "Fresh, dried, cooked, or in prepared products.",
        "safety": "Medicinal products may not suit everyone; discuss them with a qualified professional.",
    },
    {
        "name": "Brahmi",
        "icon": "🌿",
        "description": "A name used for plants discussed in traditional Ayurvedic literature.",
        "traditional": "Traditionally discussed in wellbeing contexts; plant names and products can vary.",
        "forms": "Prepared extracts and other products are commonly discussed.",
        "safety": "Product identity, quality, and interactions matter; seek professional advice before medicinal use.",
    },
]

PANCHAKARMA_PROCEDURES = [
    {
        "name": "Vamana",
        "icon": "🌿",
        "description": "A classical procedure described in Ayurvedic sources within a practitioner-led care framework.",
        "context": "Its traditional context and appropriateness are determined through individual professional assessment.",
    },
    {
        "name": "Virechana",
        "icon": "🍃",
        "description": "A classical procedure named in traditional Panchakarma descriptions.",
        "context": "It is not a self-directed cleanse or a home remedy. Any consideration requires qualified supervision.",
    },
    {
        "name": "Basti",
        "icon": "🧘",
        "description": "A traditional procedure included among the classical Panchakarma practices.",
        "context": "It must not be interpreted as instructions for an enema or other home procedure.",
    },
    {
        "name": "Nasya",
        "icon": "🌬️",
        "description": "A traditional procedure discussed in Ayurvedic literature.",
        "context": "The term does not provide instructions for using substances in the nose; professional assessment is essential.",
    },
    {
        "name": "Raktamokshana",
        "icon": "🩺",
        "description": "A classical procedure referenced in some traditional Panchakarma frameworks.",
        "context": "This is not guidance for bloodletting. Do not attempt it outside qualified professional care.",
    },
]

PANCHAKARMA_MYTHS = [
    ("Panchakarma is simply a detox program.", "That is an oversimplification. Panchakarma is a traditional Ayurvedic therapeutic framework with supervised assessment and care."),
    ("Everyone can undergo Panchakarma.", "Suitability differs and requires assessment by an appropriately qualified practitioner."),
    ("Online instructions make Panchakarma safe to do at home.", "They do not. Do not attempt Panchakarma procedures at home based on this website."),
    ("A traditional procedure can replace prescribed treatment.", "Do not stop or change prescribed care without speaking with the healthcare professional responsible for it."),
]

# Each tuple is: title, category slug, summary, body.
WELLNESS_ARTICLES = [
    (
        "Ayurveda: a traditional system of health",
        "ayurveda",
        "An introduction to Ayurveda's historical roots and whole-of-life perspective.",
        "Ayurveda is a traditional system of health that developed in South Asia. Its teachings discuss health through ideas about daily routine, food, the seasons, and balance. Concepts such as doshas belong to this traditional framework; they are not a medical test or diagnosis. People interested in Ayurveda can learn about its history while continuing to use qualified, evidence-based healthcare for health concerns.",
    ),
    (
        "Panchakarma: understanding the traditional context",
        "panchakarma",
        "Learn why Panchakarma is described as a practitioner-supervised Ayurvedic framework.",
        "Panchakarma is a group of traditional Ayurvedic procedures and related care. It is not a general-purpose cleanse or a do-it-yourself routine. Procedures, preparation, and follow-up described in traditional practice require assessment and supervision by appropriately qualified professionals. This overview does not explain how to perform a procedure. Never attempt Panchakarma procedures at home based on this website.",
    ),
    (
        "Building a balanced Indian meal",
        "nutrition",
        "Combine vegetables, fruits, grains, and protein foods in flexible everyday meals.",
        "A balanced meal can include a variety of vegetables and fruit, grains such as rice or roti, and protein foods such as dal, beans, chickpeas, eggs, fish, or other suitable choices. Curd or an appropriate alternative may fit some meals. Preferences, culture, allergies, access, and health needs vary, so this is general education rather than an individual diet prescription.",
    ),
    (
        "Yoga and everyday movement",
        "yoga",
        "Explore gentle movement as one possible part of an active lifestyle.",
        "Yoga includes movement, breathing, and attention practices with many traditions and styles. Choose activities that suit your abilities and surroundings, and adapt or stop if something causes pain, dizziness, or unusual discomfort. A qualified instructor can help with safe modifications. Yoga is not a substitute for medical evaluation or treatment.",
    ),
    (
        "Hydration throughout the day",
        "hydration",
        "Water is a useful everyday drink; fluid needs differ between people and situations.",
        "Water is a practical way to meet everyday fluid needs. Needs can vary with climate, activity, age, pregnancy, medicines, and health conditions. Unsweetened drinks can be useful choices, while frequent sugary drinks can add a lot of free sugar. If a clinician has advised you to limit fluids, follow that individual advice.",
    ),
    (
        "Healthy sleep routines",
        "sleep",
        "Consistent routines and a comfortable sleep environment can support healthy sleep habits.",
        "A regular wind-down routine, a comfortable and safe sleep space, and a consistent schedule may help support sleep habits. Work, caregiving, health conditions, medicines, and life circumstances can affect sleep. Ongoing or severe sleep difficulties are worth discussing with a qualified healthcare professional.",
    ),
    (
        "Finding movement that works for you",
        "physical-activity",
        "Everyday movement can take many forms and can be adapted to individual ability.",
        "Walking, dancing, household activities, sport, and adapted movement are all ways people may be active. Start from your current ability and choose something practical and safe for you. People with symptoms, mobility limitations, or health concerns can ask a healthcare professional about suitable activity.",
    ),
    (
        "Everyday mental wellbeing",
        "mental-wellbeing",
        "Connection, rest, and support can all be part of looking after emotional wellbeing.",
        "People support their wellbeing in different ways, including time with trusted people, rest, enjoyable activities, and asking for help. These practices do not replace professional mental healthcare. If distress is persistent, severe, or affecting daily life, consider speaking with a qualified professional. If someone may be in immediate danger, contact local emergency services.",
    ),
    (
        "Choosing reliable health information",
        "health-awareness",
        "Check who created health information, what evidence supports it, and when to seek care.",
        "When reading health information, check the source, date, evidence, and whether the advice applies to your circumstances. Be cautious of promises of guaranteed cures or pressure to stop prescribed treatment. A qualified healthcare professional can help interpret information alongside your health history and current medicines.",
    ),
]

# Each item is: question, four options, correct option index, explanation.
QUIZ_QUESTIONS = {
    "Ayurveda": [
        ("Ayurveda is best described as…", ["A traditional South Asian system of health", "A laboratory test", "A single diet", "A modern medical specialty"], 0, "Ayurveda is a traditional system with its own historical concepts and practices."),
        ("Doshas are…", ["Traditional Ayurvedic concepts", "Blood groups", "A routine medical diagnosis", "Food allergies"], 0, "Doshas are part of traditional Ayurvedic theory and are not medical diagnoses."),
        ("Should a website questionnaire diagnose your dosha?", ["No; it can only support educational reflection", "Yes, if it has enough questions", "Yes, for children only", "Only when symptoms are listed"], 0, "A short questionnaire cannot provide a medical or professional assessment."),
        ("Which topics are commonly discussed in Ayurvedic lifestyle teachings?", ["Routine, food, and seasonal habits", "Only prescription medicines", "Only laboratory values", "Only athletic training"], 0, "Daily routine, food, and seasonal awareness are common themes in traditional teachings."),
        ("A person considering an herbal product should…", ["Discuss it with a qualified healthcare professional", "Assume all natural products are risk-free", "Stop prescribed medicines first", "Use the largest available amount"], 0, "Products can have risks or interactions; seek qualified advice before medicinal use."),
        ("Traditional Ayurvedic descriptions should be treated as…", ["Traditional concepts, not proven individual diagnoses", "A replacement for every medical assessment", "A guarantee of treatment results", "A way to identify every disease"], 0, "Traditional concepts and medical diagnosis are different kinds of assessment."),
        ("When making a major health decision, it is sensible to…", ["Talk with an appropriately qualified professional", "Rely only on a quiz", "Ignore current treatment", "Follow an online trend"], 0, "Professional guidance can account for personal health history and current care."),
        ("Seasonal food awareness means…", ["Noticing seasonal foods and local availability", "Eating only one food group", "Avoiding all cooked foods", "Following a restrictive cleanse"], 0, "Seasonal awareness is an educational concept, not a requirement to restrict foods."),
        ("What is a responsible way to learn about Ayurveda?", ["Study its traditional context and note its limits", "Treat every traditional claim as established evidence", "Use it to self-treat serious symptoms", "Skip professional care"], 0, "Learning can respect traditional context while distinguishing it from evidence-based medical advice."),
        ("Ayurveda and modern healthcare…", ["Have different approaches; qualified care matters", "One must always replace the other", "Use exactly the same terminology", "Are both diagnoses made by this quiz"], 0, "They have different frameworks; no system universally replaces the other."),
    ],
    "Panchakarma": [
        ("Panchakarma is…", ["A traditional Ayurvedic therapeutic framework", "A general home cleanse", "A meal plan", "A fitness test"], 0, "Panchakarma refers to a group of traditional Ayurvedic practices."),
        ("Who should determine whether a procedure is appropriate?", ["An appropriately qualified practitioner after assessment", "A social media poll", "A quiz score", "A friend"], 0, "Individual suitability requires professional assessment."),
        ("Should Panchakarma procedures be attempted at home from website instructions?", ["No", "Yes, if brief", "Only after fasting", "Only for adults"], 0, "Do not attempt Panchakarma procedures at home based on this website."),
        ("Which is the safest description of the five classical procedures?", ["Traditional practices requiring professional supervision", "Do-it-yourself steps", "Guaranteed cures", "Universal wellness exercises"], 0, "They are procedures in a traditional framework and should not be treated as DIY activities."),
        ("Is Panchakarma simply a detox program?", ["No; that is an oversimplification", "Yes, for everyone", "Yes, and it needs no assessment", "Only when done at home"], 0, "Calling it a simple detox program omits its traditional framework and supervised context."),
        ("Does everyone have the same suitability for Panchakarma?", ["No; individual assessment matters", "Yes, regardless of health", "Yes, if they are young", "Only medicines affect suitability"], 0, "Suitability can vary with a person's health and circumstances."),
        ("What should someone do about medicines before considering a procedure?", ["Discuss medicines and treatment with a qualified professional", "Stop them without advice", "Double them", "Ignore them"], 0, "Medicines and other treatments need professional consideration."),
        ("Children, older adults, and pregnant people should…", ["Seek appropriate professional guidance", "Follow generic online instructions", "Assume the same plan fits everyone", "Avoid mentioning medicines"], 0, "These groups need individualized professional guidance."),
        ("What does the assessment stage represent?", ["Professional review before any care is planned", "A guarantee of suitability", "A home procedure", "A quiz result"], 0, "Assessment is a professional decision point, not a guarantee that a procedure is suitable."),
        ("If a health concern is serious or worsening, a person should…", ["Seek qualified medical advice", "Try a procedure first", "Wait for an online quiz", "Stop all treatment"], 0, "Qualified medical advice is important for serious or worsening health concerns."),
    ],
    "Healthy Diet": [
        ("A balanced meal can include…", ["Vegetables, grains, and protein foods", "Only one food group", "Only sweet drinks", "Only supplements"], 0, "A varied plate can include produce, grains, and protein foods."),
        ("Which is an example of a whole grain?", ["Brown rice", "Sugar syrup", "Candy", "Soft drink"], 0, "Brown rice is a whole-grain option."),
        ("Which is a plant-based protein food?", ["Dal or beans", "Fruit juice", "Table salt", "Cooking oil"], 0, "Pulses such as dal and beans are protein-containing foods."),
        ("A useful everyday drink for hydration is usually…", ["Water", "Sugary soda", "Energy drink", "Sweetened syrup"], 0, "Water is a practical everyday drink; individual fluid needs vary."),
        ("A healthy eating pattern generally benefits from…", ["Variety across food groups", "Avoiding all fruits", "Eating only one grain", "Skipping meals as a rule"], 0, "Variety helps include different foods and nutrients."),
        ("Which is a nutritious snack option?", ["Fruit or roasted legumes", "Only sweets", "Sugary drinks", "Highly salted snacks at every meal"], 0, "Fruit and roasted legumes are examples of snack choices."),
        ("Milk alternatives should be chosen with attention to…", ["Personal needs and suitability", "A requirement that everyone use one type", "Replacing all meals", "Medical claims on the label"], 0, "Dairy and alternatives can suit different people; needs vary."),
        ("Healthy fats can be found in…", ["Nuts and seeds", "Soft drinks", "Candy", "Added sugar"], 0, "Nuts and seeds are examples of foods containing unsaturated fats."),
        ("An educational meal planner should…", ["Offer flexible examples, not a medical prescription", "Prescribe a disease-specific diet", "Set a strict weight-loss target", "Recommend fasting to everyone"], 0, "General meal examples are not individualized medical advice."),
        ("Someone with a health condition or food allergy should…", ["Ask a qualified professional about individual needs", "Follow a generic plan without changes", "Stop prescribed care", "Avoid all food groups"], 0, "Individual dietary needs may require professional advice."),
    ],
    "Yoga": [
        ("Yoga may include…", ["Movement, breathing, and attention practices", "Only competitive sport", "A medical diagnosis", "A substitute for every treatment"], 0, "Yoga includes a range of movement and attention practices."),
        ("If a pose causes pain or dizziness, a person should…", ["Stop or adapt and seek guidance if needed", "Push through it", "Hold their breath", "Add more weight"], 0, "Pain or dizziness is a reason to stop or adapt an activity."),
        ("Yoga practice should be adapted to…", ["A person's abilities and circumstances", "One universal level", "A quiz score", "A fixed online challenge"], 0, "Abilities and health circumstances differ."),
        ("A qualified yoga instructor can help with…", ["Safe modifications", "Diagnosing disease", "Changing prescriptions", "Guaranteeing a cure"], 0, "Instructors may guide movement modifications; diagnosis belongs to qualified healthcare professionals."),
        ("Yoga is best viewed as…", ["One possible part of a broader lifestyle", "A guaranteed cure", "A replacement for medical evaluation", "A required treatment for everyone"], 0, "Yoga is not a substitute for medical evaluation or treatment."),
        ("For a beginner, a sensible approach is to…", ["Choose a comfortable, suitable level", "Start with the hardest poses", "Ignore symptoms", "Copy every online routine"], 0, "A comfortable and suitable starting point is safer than forcing advanced practice."),
        ("Breathing practices should be…", ["Comfortable and stopped if they cause discomfort", "Forced for as long as possible", "Used to treat emergencies", "Done while dizzy"], 0, "Stop a practice if it causes unusual discomfort and seek guidance when needed."),
        ("People with mobility limitations may…", ["Ask about appropriate adaptations", "Assume yoga is inaccessible", "Ignore their limitations", "Avoid all movement forever"], 0, "Activities can often be adapted with suitable guidance."),
        ("Which statement about yoga benefits is responsible?", ["Experiences vary; avoid promises of guaranteed outcomes", "It cures every condition", "It always replaces medicine", "It has no need for adaptation"], 0, "Avoid universal claims and choose practices appropriate to the individual."),
        ("A yoga class should encourage participants to…", ["Respect limits and use modifications", "Compete through pain", "Ignore the instructor's safety cues", "Stop prescribed medicine"], 0, "Respecting limits and using modifications supports safer participation."),
    ],
    "General Health Awareness": [
        ("When reading health information, check…", ["The source, date, evidence, and relevance", "Only the headline", "Whether it promises a cure", "The number of emojis"], 0, "Source quality and context matter when assessing health information."),
        ("Before stopping a prescribed medicine, a person should…", ["Speak with the prescribing professional", "Stop immediately based on a post", "Ask an online quiz", "Replace it with an herb"], 0, "Medication changes should be discussed with a qualified healthcare professional."),
        ("A quiz on this website is intended for…", ["Education and awareness", "Medical diagnosis", "Treatment selection", "Emergency triage"], 0, "The quiz is educational and does not assess or diagnose health conditions."),
        ("A guaranteed cure claim should be treated with…", ["Caution", "Automatic trust", "A larger purchase", "No questions"], 0, "Be cautious of claims promising guaranteed cures."),
        ("For a serious or urgent health concern, seek…", ["Qualified medical care or local emergency help", "A wellness quiz", "A social media vote", "A diet card"], 0, "Serious or urgent concerns need qualified care, not an educational website."),
        ("Why mention medicines when considering a new product or procedure?", ["Interactions and individual health factors may matter", "Medicines never interact", "To replace professional advice", "Only for quiz scoring"], 0, "A professional can review possible interactions and relevant health factors."),
        ("Which is a sensible approach to everyday health information?", ["Use it as general education and ask professionals about personal care", "Treat it as a personal prescription", "Ignore current care", "Assume it is suitable for every age"], 0, "General information does not account for each person's health history."),
        ("Why do individual health needs differ?", ["Health history, age, medicines, and circumstances vary", "Everyone has identical needs", "Only location matters", "Needs are decided by a quiz"], 0, "Many personal and medical factors can affect health decisions."),
        ("What should you do if information conflicts with advice from your clinician?", ["Discuss the difference with the clinician", "Stop treatment without asking", "Follow whichever is more dramatic", "Ignore both"], 0, "Your clinician can help apply evidence and context to your care."),
        ("Health education content should clearly distinguish…", ["Traditional concepts and established medical advice", "Facts and typography", "Search and filters", "Icons and images"], 0, "Clear distinctions help readers understand the limits of educational material."),
    ],
}
