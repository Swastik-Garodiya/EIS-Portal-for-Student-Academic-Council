"""Initial tasks for council members, from the 2026-27 induction deck ("Initial Tasks for Members").

Each post has one starter task. The Academic Analyst task uses the cases from the
Academic Analyst Case Study Workbook (fictional training cases, NCERT/CBSE context).
"""

TASKS = {
    "mentor": dict(
        title="Basic Tutor Test",
        summary="Take the mandatory Basic Tutor Test in the school computer lab: a 25-minute test on basic concepts from the "
        "grades below yours, followed by a short oral check with the Student Support Secretary.",
        kind="test",
    ),
    "analyst": dict(
        title="Case Study",
        summary="Complete the case study assigned by your Research and Insights Secretary, using the standard response framework.",
        kind="case_study",
    ),
    "curator": dict(
        title="Chapter Resources",
        summary="Prepare academic content and resources for the chapter allotted to you in Academic Resources.",
        kind="chapter",
    ),
    "class_rep": dict(
        title="Class Academic Review",
        summary="Observe and analyse the academic condition of your class. Identify recurring difficulties, learning gaps "
        "and areas for improvement, and run a short student survey based on what you observe.",
        kind="form",
    ),
    "grade_rep": dict(
        title="Grade Academic Review",
        summary="Analyse the academic condition of your grade. Consolidate the Class Representatives' observations "
        "and run a short grade-level survey on the concerns you find.",
        kind="form",
    ),
    "student_support_sec": dict(
        title="Monitor Student Support Cell",
        summary="Monitor the progress of every mentor in your cell and hold the oral check for each Basic Tutor Test.",
        kind="monitor",
    ),
    "resource_sec": dict(
        title="Monitor Academic Resources Cell",
        summary="Monitor the progress of every curator in your cell on their allotted chapter.",
        kind="monitor",
    ),
    "research_sec": dict(
        title="Monitor Research and Insights Cell",
        summary="Assign a case study to every analyst in your cell, then review and score each submission.",
        kind="monitor",
    ),
    "general_sec": dict(
        title="Oversee Initial Assignments",
        summary="Oversee the execution of all initial assignments and review the Class and Grade Representatives' reviews.",
        kind="monitor",
    ),
}

# Posts whose members submit something on this page.
SUBMITTING_ROLES = ("analyst", "class_rep", "grade_rep")
TRACKED_ROLES = ("mentor", "analyst", "curator", "class_rep", "grade_rep")

# Who monitors and reviews each tracked post (seniors see and review everything).
MONITORS = {
    "student_support_sec": ("mentor",),
    "resource_sec": ("curator",),
    "research_sec": ("analyst",),
    "general_sec": TRACKED_ROLES,
}

SAFEGUARD_NOTE = (
    "Write about subjects and chapters only. Do not name teachers, and do not include any student's name or marks."
)

FORM_QUESTIONS = {
    "class_rep": [
        "Overall academic condition of your class: what is going well and what is not?",
        "Recurring difficulties: which subjects and chapters do many students find hard?",
        "Learning gaps and areas that need improvement",
        "Student survey: how many students did you ask, and what did you ask them?",
        "Survey findings: what did students say? Give counts where you can.",
        "One thing the Council should fix first for your class",
    ],
    "grade_rep": [
        "Overall academic condition of your grade",
        "What the Class Representatives observed: which concerns repeat across sections, and which are one-offs?",
        "Top chapters by concern across sections, with the number of sections for each",
        "Grade survey: how many students did you ask, from which sections, and what did you ask?",
        "Survey findings: what did students say? Give counts where you can.",
        "Asks of the Council",
    ],
}

# Standard analytical response framework (workbook p.15). Each heading is one answer box.
RESPONSE_FRAMEWORK = [
    ("Identified academic issue",
     "State the issue precisely. Identify the affected skill, concept, learner group or assessment feature. "
     "Avoid labels such as “weak students” or “poor teaching”."),
    ("Supporting evidence",
     "Quote or calculate relevant evidence from the case. Distinguish quantitative results from qualitative "
     "observations. Explain why each item matters."),
    ("Analysis and possible explanations",
     "Offer more than one plausible explanation where appropriate. Link each explanation to evidence and "
     "identify what would confirm or weaken it."),
    ("Recommended intervention",
     "Describe a realistic action, who will implement it, for whom, and over what period. Explain why it "
     "addresses the identified need."),
    ("Expected measurable outcome",
     "Specify what should change, by how much or to what standard, when it will be checked and what evidence "
     "will demonstrate improvement."),
    ("Limitations or additional information required",
     "State what cannot yet be concluded, potential bias or confounding factors, and the next information needed."),
]

CASE_INSTRUCTIONS = [
    "Read the complete case before writing a conclusion. Do not treat the first visible error as the root cause.",
    "Separate observations, interpretations and assumptions. Only observations are directly provided in each case.",
    "Use the evidence given. Show calculations where useful; do not invent missing figures.",
    "Consider at least two plausible explanations where the evidence permits.",
    "Make recommendations specific, feasible and proportionate to the evidence.",
    "Define success before the intervention begins, including a baseline and a follow-up check.",
    "Do not infer motivation, ability or teacher effectiveness from marks alone.",
]

# Evaluation rubric, 100 marks (workbook p.15).
RUBRIC = [
    ("evidence", "Evidence interpretation", 25),
    ("reasoning", "Analytical reasoning", 25),
    ("limitations", "Limitations and inquiry", 15),
    ("recommendation", "Recommendation quality", 25),
    ("clarity", "Clarity and professional communication", 10),
]


def score_band(total):
    if total >= 90:
        return "Highly developed analysis"
    if total >= 75:
        return "Strong analysis"
    if total >= 60:
        return "Developing analysis"
    return "Further practice needed"


CASES = [{'number': 1,
  'title': 'The Disappearing Shadow',
  'level': 'Foundation',
  'grade_label': 'Class VI',
  'subject': 'Science',
  'focus': 'Conceptual understanding • Memorisation vs meaning',
  'background': 'A Class VI section has completed the NCERT-aligned unit on light, shadows and reflection. '
                'In a short test, most learners correctly reproduce definitions and label a diagram of a '
                'shadow. The science teacher is unsure whether they can use these ideas to explain everyday '
                'observations.',
  'evidence': [('Written test (30 marks)',
                'Section A: definitions and labelled diagrams — class average 25/30. Section B: explain and '
                'predict — class average 11/20.'),
               ('Sample response',
                'Question: “Why does a shadow change length during the day?” Student A: “A shadow is a dark '
                'area formed when light is blocked.” Student B: “Because the Sun moves, the shadow becomes '
                'short at noon.” Neither response explains the relationship between light source, object and '
                'surface.'),
               ('Practical observation',
                'In groups, 21 of 30 students correctly made a shadow using a torch and an opaque object. '
                'When asked to predict what happens if the torch is moved lower, only 9 made a correct '
                'prediction before trying it.'),
               ('Teacher note',
                'Students were attentive during demonstrations. The class had only one opportunity to handle '
                'the equipment themselves.')],
  'questions': ['What is the central learning issue? Distinguish what students can recall from what they can '
                'explain or do.',
                'Which two or more pieces of evidence most strongly support your interpretation?',
                'What are plausible reasons for the gap between written recall and prediction? Identify at '
                'least two, without assuming a single cause.',
                'What further evidence would help you distinguish a conceptual gap from limited practical '
                'experience or unclear question wording?',
                'Propose a short, feasible learning activity and explain how it targets the issue.',
                'What specific evidence would show that understanding has improved, beyond a higher score on '
                'a definition test?']},
 {'number': 2,
  'title': 'The Recipe That Wouldn’t Scale',
  'level': 'Foundation',
  'grade_label': 'Class VII',
  'subject': 'Mathematics',
  'focus': 'Application-based learning • Subject-specific gap',
  'background': 'A Class VII group has studied fractions, ratios and proportion in line with the relevant '
                'NCERT learning sequence. Most students complete routine textbook exercises accurately, but '
                'a classroom task involving a recipe produces mixed results.',
  'evidence': [('Routine exercise',
                'On 10 direct fraction and ratio questions, 26 of 32 students scored 8 or more.'),
               ('Application task',
                'A recipe uses 2/3 cup of flour for 4 servings. Students must find the quantity for 6 '
                'servings. Only 13 of 32 gave 1 cup and showed a valid method; 8 multiplied 2/3 by 6; 6 '
                'added 2 cups; 5 left the question blank.'),
               ('Pair discussion',
                'Several students said, “We know we have to multiply, but we don’t know by what.” Two pairs '
                'drew diagrams and arrived at a correct answer.'),
               ('Teacher observation',
                'The class has practised equivalent fractions and unitary method separately. Few tasks have '
                'required students to choose which method is appropriate.')],
  'questions': ['Identify the specific mathematical difficulty. Is it primarily fraction computation, '
                'proportional reasoning, or selecting a strategy?',
                'Interpret the response patterns. What do the incorrect methods reveal, and what do they not '
                'reveal?',
                'What possible factors could explain success on routine questions but difficulty in the '
                'recipe context?',
                'What short diagnostic task could separate computational errors from misunderstanding of the '
                'relationship between servings and ingredients?',
                'Recommend an intervention that includes representation, discussion and independent '
                'practice. Explain why each element is needed.',
                'How would you measure transfer to a new context rather than improvement on a repeated '
                'recipe question?']},
 {'number': 3,
  'title': 'The Passage with Two Meanings',
  'level': 'Foundation',
  'grade_label': 'Class VIII',
  'subject': 'English',
  'focus': 'Assessment analysis • Critical interpretation',
  'background': 'A Class VIII English assessment was designed to check reading comprehension, inference and '
                'evidence-based interpretation. The paper includes a prose passage, vocabulary items and '
                'short-answer questions. Teachers report that students found the paper difficult, but the '
                'marks alone do not explain why.',
  'evidence': [('Question-level results',
                'Q1 literal retrieval: 84% correct; Q2 vocabulary in context: 72%; Q3 infer the narrator’s '
                'attitude: 38%; Q4 support an interpretation with textual evidence: 31%.'),
               ('Question wording',
                'Q3 asks, “What does the narrator really think of the visitor?” The passage contains mixed '
                'signals: polite dialogue but critical internal narration.'),
               ('Student responses',
                'A number of students quote a sentence but do not explain how it supports their '
                'interpretation. Others give a plausible interpretation with no quotation.'),
               ('Teacher note',
                'The class practised textbook comprehension questions, but most recent practice questions '
                'asked for direct retrieval. The marking guide awards one mark for the interpretation and '
                'one for evidence, without examples of acceptable alternatives.')],
  'questions': ['What does the question-level pattern suggest about students’ reading skills?',
                'Which evidence points to a student learning gap, and which evidence raises questions about '
                'assessment design or marking?',
                'Could the low score on Q3 reflect more than one issue? Explain.',
                'What would you review in the paper, marking scheme and classroom practice before concluding '
                'that students cannot infer meaning?',
                'Suggest one instructional response and one assessment improvement. Keep them distinct.',
                'What indicators would show that students can make and justify inferences on an unfamiliar '
                'passage?']},
 {'number': 4,
  'title': 'A Map Is More Than a Picture',
  'level': 'Foundation',
  'grade_label': 'Class VI',
  'subject': 'Social Science',
  'focus': 'Learning resources • Curriculum alignment',
  'background': 'In a Class VI Geography unit, learners have studied maps, directions, symbols and scale '
                'through an NCERT-based sequence. Students can name map elements, but their performance '
                'varies when asked to use a map to answer a practical question.',
  'evidence': [('Worksheet results',
                'On a matching task for symbols and directions, 28 of 34 students scored at least 80%. On a '
                'task requiring them to estimate which route is shorter using a simple map scale, 12 scored '
                'at least 80%.'),
               ('Resource review',
                'The textbook example includes a clearly labelled map. The worksheet used by the class '
                'contains a different symbol key and a scale bar printed faintly; some copies are blurred.'),
               ('Student comments',
                '“I know north is at the top” and “I did not see the scale clearly” were both recorded. '
                'Three students used the symbol key from the textbook rather than the worksheet.'),
               ('Classroom observation',
                'The teacher modelled one route-distance example on the board. Students then completed six '
                'similar questions independently; there was no discussion of how to check an estimate.')],
  'questions': ['State the learning issue(s) that can reasonably be identified from the evidence.',
                'How might resource quality, prior knowledge and instructional sequence each have influenced '
                'performance?',
                'What can you infer from the difference between symbol-recognition and route tasks? What can '
                'you not infer?',
                'What additional checks would help establish whether the worksheet itself created an '
                'avoidable barrier?',
                'Recommend practical changes to teaching and materials while preserving the intended '
                'learning outcome.',
                'How would you evaluate whether students can independently interpret a new map, not merely '
                'remember the class example?']},
 {'number': 5,
  'title': 'The Algebra Dip',
  'level': 'Intermediate',
  'grade_label': 'Class IX',
  'subject': 'Mathematics',
  'focus': 'Academic trends • Assessment analysis',
  'background': 'A Class IX mathematics team reviews three common assessments across one term. The school '
                'follows the CBSE curriculum and NCERT textbook sequence. The team wants to understand why '
                'overall mathematics scores appear stable while performance in algebra-related questions '
                'fluctuates.',
  'evidence': [('Common assessment trend',
                'Class average: Unit 1 = 68%, Unit 2 = 70%, Unit 3 = 69%. Algebra item accuracy: 71%, 54%, '
                '49% respectively. Geometry item accuracy: 66%, 72%, 74%.'),
               ('Error coding in Unit 3',
                'Among 40 incorrect responses to linear-equation questions: 17 sign/transposition errors; 11 '
                'errors in forming an equation from a word problem; 7 incomplete working; 5 arithmetic '
                'slips.'),
               ('Subgroup pattern',
                'Students in the top achievement quartile maintained above 80% accuracy. The middle quartile '
                'fell from 62% to 45% on algebra items. The lowest quartile remained near 30%.'),
               ('Teacher observation',
                'The class moved from one-step equations to multi-step and context-based problems. '
                'Attendance during the two lessons introducing word problems was lower than usual; no '
                'attendance-linked analysis has been done.')],
  'questions': ['Describe the most important trend. Why would the overall class average conceal it?',
                'Which error categories indicate different learning needs? Use the data to prioritise.',
                'Offer at least two plausible explanations for the decline, and state what evidence would '
                'test each explanation.',
                'Are comparisons across the three assessments fully valid? What information about question '
                'difficulty, coverage and marking is needed?',
                'Design a differentiated but manageable response for the middle and lowest quartiles without '
                'neglecting higher achievers.',
                'Set measurable short-term and follow-up indicators to determine whether the response '
                'improves algebraic reasoning and retention.']},
 {'number': 6,
  'title': 'The Healthy Plant Paradox',
  'level': 'Intermediate',
  'grade_label': 'Class IX',
  'subject': 'Science (Biology)',
  'focus': 'Conceptual understanding • Practical application',
  'background': 'After an NCERT-aligned Class IX unit on tissues and basic plant processes, students perform '
                'well on textbook questions about plant structures. In a school garden observation task, '
                'however, their explanations of plant growth are inconsistent.',
  'evidence': [('Written quiz',
                'Average score 78%. Questions asking students to name structures and reproduce functions had '
                '85% average accuracy; questions asking them to explain a plant-growth observation had 52%.'),
               ('Observation log',
                'Two similar seedlings were placed in different conditions. Students recorded height, leaf '
                'colour and soil moisture for 10 days. Several groups concluded that the taller plant was '
                '“healthier” without considering leaf colour or moisture.'),
               ('Sample explanation',
                '“Plant A grew more because it got more water.” The log shows Plant A received more water '
                'but also less sunlight; the task did not control all variables.'),
               ('Teacher note',
                'Students were shown how to record observations but had limited practice identifying '
                'variables and distinguishing correlation from cause.')],
  'questions': ['What is the main analytical concern: recall, interpretation of evidence, experimental '
                'design, or a combination?',
                'Use the data and sample explanation to identify what students appear able to do and where '
                'reasoning breaks down.',
                'Why would it be unsafe to conclude that water caused the difference in growth?',
                'What additional information or a redesigned investigation would support a stronger '
                'conclusion?',
                'Recommend a learning sequence that develops observation, variable control and '
                'evidence-based explanation.',
                'What student work would provide convincing evidence of improvement in scientific '
                'reasoning?']},
 {'number': 7,
  'title': 'The Data Table Debate',
  'level': 'Intermediate',
  'grade_label': 'Class X',
  'subject': 'Social Science (Economics)',
  'focus': 'Critical thinking • Assessment alignment',
  'background': 'A Class X Economics teacher uses a short assessment after a unit on development. The stated '
                'learning outcome is that students should interpret indicators, compare development contexts '
                'and justify conclusions. The paper includes definitions, short answers and a data-based '
                'question.',
  'evidence': [('Assessment results',
                'Definitions: 91% average accuracy; explain why income alone may not represent development: '
                '63%; interpret a table comparing literacy, health and income indicators: 42%; justify a '
                'conclusion using two indicators: 35%.'),
               ('Student responses',
                'Some students select the highest-income region as “most developed” without discussing other '
                'indicators. Others list all figures but do not compare them.'),
               ('Paper design',
                'The data question provides a table but does not specify whether students should compare all '
                'indicators or select relevant ones. The marking scheme gives credit for naming indicators '
                'but little guidance on reasoning.'),
               ('Classroom practice',
                'Students completed two textbook exercises, both of which asked them to define terms or '
                'reproduce examples. No rubric for evidence-based conclusions was shared.')],
  'questions': ['To what extent does the assessment measure the stated learning outcome?',
                'Identify the difference between listing data, interpreting it and using it to justify a '
                'conclusion.',
                'What competing explanations could account for low performance: student skill, prior '
                'practice, question design or marking criteria?',
                'What revision to the assessment and classroom preparation would make the learning outcome '
                'more visible?',
                'Propose an activity in which students compare indicators and defend a conclusion while '
                'acknowledging limitations.',
                'What rubric dimensions and performance evidence would help assess improvement fairly?']},
 {'number': 8,
  'title': 'The Answer That Lost Its Meaning',
  'level': 'Intermediate',
  'grade_label': 'Class VIII',
  'subject': 'Hindi',
  'focus': 'Subject-specific learning gaps • Learning resources',
  'background': 'A Class VIII Hindi team notices that students can reproduce summaries of prose lessons but '
                'struggle to write coherent responses to unfamiliar prompts. The department uses NCERT-based '
                'texts and supplementary worksheets prepared within the school.',
  'evidence': [('Writing sample review',
                'In a 20-mark response task, 30 students averaged 14/20 for recalling the lesson summary but '
                '8/20 for explaining a character’s decision using details from the text.'),
               ('Common feedback',
                'Teachers noted repeated copying of textbook sentences, weak sequencing of ideas and limited '
                'explanation of evidence. Students reported that they were unsure how long an answer should '
                'be.'),
               ('Worksheet review',
                'Most worksheet questions ask “who”, “what” and “when”. Only one of 18 questions asks '
                'students to infer motive or support an interpretation. The model answer is a single fixed '
                'paragraph.'),
               ('Oral discussion',
                'During a guided discussion, 19 students offered relevant ideas orally; only 10 '
                'independently organised a written explanation that included supporting details.')],
  'questions': ['Identify the gap between recall, interpretation and written expression. Avoid treating them '
                'as one undifferentiated skill.',
                'Which evidence suggests students may understand more orally than they can independently '
                'express in writing?',
                'What other factors—language confidence, task expectations, writing fluency or resource '
                'design—should be investigated?',
                'What evidence would help separate a comprehension difficulty from a written-organisation '
                'difficulty?',
                'Recommend a sequence of scaffolded tasks that gradually reduces teacher support.',
                'How would you assess independent transfer to a new text and prompt?']},
 {'number': 9,
  'title': 'The Group That Always Gets It Right',
  'level': 'Advanced',
  'grade_label': 'Class X',
  'subject': 'Mathematics',
  'focus': 'Individual vs group performance • Intervention evaluation',
  'background': 'A Class X mathematics department introduced collaborative problem-solving sessions for '
                'quadratic equations. Group worksheets show strong completion rates, and teachers report '
                'lively discussion. The department must determine whether individual understanding has '
                'improved.',
  'evidence': [('Before intervention',
                'On an individual 20-mark diagnostic, the class average was 9.8. Only 35% correctly selected '
                'a suitable method for a non-routine quadratic problem.'),
               ('During intervention',
                'In groups of four, 88% of worksheet questions were completed correctly. Teacher logs show '
                'that in 9 of 12 observed groups, one or two students wrote most of the solution.'),
               ('After four weeks',
                'On an individual test with similar content but new questions, the class average was 11.2. '
                'Correct method selection rose to 46%. On a group task, accuracy remained 86%.'),
               ('Subgroup results',
                'Students who had previously scored below 8 improved by an average of 0.4 marks; students '
                'scoring 8–14 improved by 1.8; the top group improved by 1.1.'),
               ('Implementation note',
                'There was no comparison class. The post-test had slightly fewer word problems, and '
                'attendance varied across the intervention period.')],
  'questions': ['Evaluate the evidence for improvement. Distinguish group product quality from individual '
                'learning.',
                'Which changes appear meaningful, and which may be explained by test differences, attendance '
                'or other factors?',
                'What does the subgroup pattern suggest about who benefited? What additional analysis is '
                'needed before making a claim?',
                'Design a follow-up check that captures each learner’s reasoning while retaining the '
                'benefits of collaboration.',
                'Recommend whether to continue, modify or pause the intervention. Justify your decision and '
                'identify implementation safeguards.',
                'Propose a credible evaluation plan, including baseline, comparison or triangulation '
                'strategy, timeline and success criteria.']},
 {'number': 10,
  'title': 'The Practical That Tested the Wrong Thing',
  'level': 'Advanced',
  'grade_label': 'Class IX',
  'subject': 'Science (Physics)',
  'focus': 'Curriculum alignment • Assessment validity • Application',
  'background': 'A Class IX science team reviews a practical assessment linked to the NCERT-aligned unit on '
                'motion. The intended outcomes include interpreting distance-time information, describing '
                'motion and using evidence to explain changes. Results are unexpectedly low, and teachers '
                'disagree about whether the problem lies in student preparation or assessment design.',
  'evidence': [('Assessment format',
                'Students receive a distance-time graph and must calculate speed, describe the motion in '
                'each segment and explain what a horizontal segment represents. The graph uses unfamiliar '
                'intervals and a scale not used in class examples.'),
               ('Results',
                'Graph reading: 58% correct; speed calculation: 41%; description of changing motion: 33%; '
                'explanation of a horizontal segment: 27%.'),
               ('Instructional record',
                'Lesson plans show worked examples with uniform intervals and teacher-led graph '
                'construction. Student notebooks contain few independent graph-interpretation tasks.'),
               ('Student work',
                'Several students calculate using the wrong time interval. Others correctly identify a '
                'horizontal line but write “the object is moving slowly”.'),
               ('Assessment review',
                'The marking scheme awards most marks for numerical answers. It provides limited credit '
                'guidance for a correct explanation expressed in words or through a labelled diagram.')],
  'questions': ['Analyse the alignment among intended outcomes, classroom learning experiences and '
                'assessment demands.',
                'Which errors indicate conceptual misunderstanding, which may indicate unfamiliar '
                'representation or procedural difficulty, and how can you tell?',
                'Evaluate the validity and fairness of the assessment as evidence of the stated learning '
                'outcomes.',
                'What further evidence—student interviews, parallel items, lesson artefacts or '
                'moderation—would help isolate the causes?',
                'Recommend changes to both instruction and assessment while maintaining appropriate '
                'cognitive demand.',
                'Design an evaluation that checks whether students can interpret unfamiliar graphs and '
                'explain motion independently.']},
 {'number': 11,
  'title': 'The Debate Scores Went Up—Did Reasoning?',
  'level': 'Advanced',
  'grade_label': 'Class X',
  'subject': 'English',
  'focus': 'Intervention effectiveness • Critical thinking',
  'background': 'A Class X English department introduced a six-week structured discussion programme to '
                'strengthen argumentation, listening and evidence use. Teachers report greater '
                'participation. The department needs to decide whether the programme improved the intended '
                'skills and whether gains are shared across learners.',
  'evidence': [('Baseline and follow-up rubric (class average / 4)',
                'Claim: 2.4 → 3.1; Evidence: 1.8 → 2.2; Reasoning link: 1.7 → 1.9; Counterargument: 1.2 → '
                '1.8; Listening response: 2.0 → 2.9.'),
               ('Participation log',
                'Average number of spoken contributions per session increased from 18 to 27. In the final '
                'two sessions, 6 students accounted for 48% of all contributions.'),
               ('Writing transfer task',
                'On an individual written argument about a new topic, average scores increased from 10.1/20 '
                'to 11.0/20. Evidence selection improved slightly; explanation connecting evidence to claim '
                'remained weak.'),
               ('Teacher reflection',
                'Students used sentence starters and pre-selected source extracts during discussions. The '
                'follow-up writing task did not provide these supports.'),
               ('Data limitation',
                'The same teacher scored both tasks and knew which were baseline and follow-up. No second '
                'rater or comparison group was used.')],
  'questions': ['Which intended skills show the clearest improvement, and which show limited transfer? Use '
                'the rubric and participation data.',
                'Does increased participation demonstrate improved reasoning? Explain the distinction.',
                'What does the writing task suggest about transfer from supported oral discussion to '
                'independent writing?',
                'Identify threats to the strength of the evaluation, including scoring, task comparability, '
                'participation distribution and other possible influences.',
                'Recommend how the programme should be refined so that more students practise '
                'evidence-to-reasoning links and independent transfer.',
                'Design a stronger next-cycle evaluation with transparent criteria, moderation, '
                'disaggregated evidence and measurable success thresholds.']},
 {'number': 12,
  'title': 'The Water-Saving Project: Success on Paper?',
  'level': 'Advanced',
  'grade_label': 'Class VIII',
  'subject': 'Interdisciplinary (Mathematics + Science)',
  'focus': 'Learning resources • Data interpretation • Causal reasoning',
  'background': 'Class VIII students complete a school water-use project combining measurement, data '
                'handling and scientific explanation. The project is intended to assess whether learners can '
                'collect reliable data, represent it and use evidence to recommend a practical change. The '
                'final display looks polished, but the academic team questions the quality of the underlying '
                'analysis.',
  'evidence': [('Project outputs',
                'All 8 groups submitted charts and recommendations. Six groups reported that a “tap '
                'reminder” reduced water use by 30–50%.'),
               ('Data collection',
                'Groups measured water collected from one tap over different time periods. Three groups '
                'recorded readings only once before and once after; two groups changed the container; one '
                'group estimated values when the measuring jug was unavailable.'),
               ('Presentation quality',
                'Seven groups used correctly labelled bar graphs. Four graphs omitted units; two used '
                'different vertical scales that made small changes appear large.'),
               ('Student explanations',
                'Most students stated that reminders caused the reduction. One group noted that fewer '
                'students were present during the post-measurement period, but did not adjust its '
                'comparison.'),
               ('Teacher support',
                'The teacher provided a project template and sample chart. The template did not include '
                'guidance on repeated measurements, controlling conditions or acknowledging uncertainty.')],
  'questions': ['Evaluate the difference between a polished project product and reliable evidence. What can '
                'be concluded from the current data?',
                'Identify methodological weaknesses and explain how each could affect the reported '
                'reduction.',
                'What alternative explanations could account for lower post-project water use?',
                'What minimum data-collection protocol, resource support and documentation would make the '
                'next cycle more credible?',
                'Recommend how to assess both subject learning and the real-world project outcome without '
                'confusing the two.',
                'Set success criteria for data quality, student reasoning and actual water-use change. '
                'Explain how each will be measured.']}]

CASES_BY_NUMBER = {case["number"]: case for case in CASES}


def suggested_case(grade):
    """Foundation cases for Grades 6-8, Intermediate for 9-10, Advanced for 11-12."""
    level = "Foundation" if grade <= 8 else "Intermediate" if grade <= 10 else "Advanced"
    return [case["number"] for case in CASES if case["level"] == level]
