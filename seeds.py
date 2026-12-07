"""Versioned seed content (verbatim induction cases) and clearly labelled development test fixtures."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from council_portal.config import PortalConfig
from council_portal.db import utc_now_iso
from council_portal.security import hash_password

# Verbatim Appendix: Analyst_Cases_Portal.json
ANALYST_CASES_PORTAL: dict[str, Any] = {
    "title": "Academic Analysts • December 2026 induction",
    "fictional": True,
    "releaseDate": "2026-12-11",
    "dueDate": "2026-12-25",
    "timeZone": "Asia/Kolkata",
    "maxWordsPerAnswer": 100,
    "studentInstructions": "Read all four visits to your fictional classroom. In your first week, draft what you notice. In your second week, revisit your answers. Which detail best supports your idea? Did a later visit change your mind? Answer each question in your own words. Short answers are welcome.",
    "cases": [
        {
            "id": "AA-01",
            "analystGrade": 6,
            "classroomGrade": 4,
            "subject": "Mathematics",
            "title": "Who got the bigger half?",
            "visits": [
                "Two children fold paper strips in half. One strip is longer. Both children fold carefully and label each piece 'one half'. At one desk, a child holds up the longer piece and says, 'Mine cannot be a half. It is too big.'",
                "The next day, everyone can colour half of a single rectangle. When two rectangles of different sizes appear together, three pairs say the two coloured pieces must be the same size because both are halves.",
                "The teacher gives each pair two halves cut from different strips and keeps the original strips in an envelope. 'Can you tell which piece is a half?' she asks. One pair matches the pieces by length. A child at another table asks to see the paper each piece came from. When the envelopes open, the first pair changes its answer. Nobody asks them why.",
                "On Friday each child draws a cake and shades half. One child draws two unequal pieces but writes 'half' on each. Another draws two equal pieces, then draws a bigger cake and shades half of that too. Underneath she writes, 'Both can be half, but I know which cake I would share!' You can show the teacher only one of these drawings before the next lesson.",
            ],
            "questions": [
                {"id": "q1", "prompt": "What could the children already do with one shape?"},
                {"id": "q2", "prompt": "What puzzled them when they saw two shapes? Use a detail from each visit."},
                {"id": "q3", "prompt": "What could the teacher show with two sheets of paper?"},
                {"id": "q4", "prompt": "What could a child draw afterwards to show what they understood?"},
                {"id": "q5", "prompt": "Which drawing would you show the teacher first? Say what it helps you notice and one thing you still want to ask its artist."},
            ],
        },
        {
            "id": "AA-02",
            "analystGrade": 6,
            "classroomGrade": 3,
            "subject": "English",
            "title": "The story behind the umbrella",
            "visits": [
                "The class reads, 'Aman ran back for his umbrella.' Children quickly answer, 'What did Aman fetch?' When asked why he ran back, one says, 'It was raining.' Another says, 'He left it on the bus.' The page gives no clue about the weather.",
                "In another story a girl puts her wet shoes in the sun. This time two children point to the words 'wet shoes' to explain their guesses. Others wait to hear the teacher's answer before opening their books.",
                "The teacher reads a third line: 'Aman shook the drops from his umbrella before he went inside.' Children look back at their first guesses. One child now points to 'drops'. Another says a sprinkler could have made the umbrella wet. Their neighbour rubs out her first answer because, she whispers, 'You can only write one.'",
                "The next story says a boy walks into class with flour on his sleeves. One reader says he baked bread. Another thinks he helped carry a flour sack. Both point to the same word. The teacher has room on the board for one more sentence and wants the class to decide which guess fits it best.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Which question could children answer straight from the story?"},
                {"id": "q2", "prompt": "Pick one guess. Which words support it, or what clue is missing?"},
                {"id": "q3", "prompt": "What could partners do to help each other find a clue?"},
                {"id": "q4", "prompt": "What would you listen for the next time a child says, 'I think ...'?"},
                {"id": "q5", "prompt": "Write that extra sentence. Which guess would it help a reader choose, and which word or words would do the work?"},
            ],
        },
        {
            "id": "AA-03",
            "analystGrade": 7,
            "classroomGrade": 5,
            "subject": "Mathematics",
            "title": "A ruler with a broken end",
            "visits": [
                "Pupils measure a pencil from zero to 8 cm. Nearly every pair records 8 cm. One pupil says, 'Just read the number at the tip.' The teacher draws attention to the equal spaces between marks.",
                "In the next lesson the end of a cardboard ruler is torn. A ribbon starts at the 3 cm mark and ends at 11 cm. Of eight pairs, five write 11 cm. Two count the spaces and write 8 cm. One leaves the box empty.",
                "Pairs receive a paper number line with no zero and no centimetre labels. A child marks a jump from 4 to 9 and taps six marks aloud. Her partner draws five small arches between the marks. Both change their written answer to five when they compare sheets. Only the partner has drawn anything that shows how they decided.",
                "Working alone, a child measures a crayon from 2 to 7 and writes '5 cm'. Next to it he draws five marks, with only four gaps between them. His neighbour gets the same answer but draws five gaps. You have time to suggest one question the teacher could ask before collecting the books.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Why did reading the last number seem to work on the first day?"},
                {"id": "q2", "prompt": "Which detail shows that some pupils understood the second task?"},
                {"id": "q3", "prompt": "Suggest a short ruler activity that a pair could try at a desk."},
                {"id": "q4", "prompt": "Give a new start and end mark. What would a pupil need to explain?"},
                {"id": "q5", "prompt": "Ask a question that could reveal how these two children got the same answer. What might their replies tell you?"},
            ],
        },
        {
            "id": "AA-04",
            "analystGrade": 7,
            "classroomGrade": 4,
            "subject": "Environmental Studies",
            "title": "Where did the puddle go?",
            "visits": [
                "After rain, the class sees a puddle shrink on the playground. One pupil says the water went into the soil. Several others agree. The teacher asks the class to remember what the ground was made of. The bell rings before anyone answers.",
                "Later the class sees a wet patch drying on a steel tray. Several children again say the water went into the ground. A child points out that the tray has no holes. Two children change their drawings, but you cannot see what they draw.",
                "Children put a spoonful of water on a tile and another on soil in a shallow bowl. One pupil outlines the wet patch on the tile with chalk. Another draws the dark patch on the soil. When both patches become hard to see, a pair writes 'same thing happened'. Their drawings show the tops of the surfaces only.",
                "The next day a child lifts the soil bowl and spots water in the saucer underneath. The tile still has its chalk outline. A classmate says, 'Now we know where ALL the water went!' The teacher has five minutes left and asks pairs to write one thing their drawings show and one question the drawings leave open.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Why was the soil idea reasonable for the first puddle?"},
                {"id": "q2", "prompt": "What did the child notice about the tray? Which question is still open?"},
                {"id": "q3", "prompt": "What two wet surfaces could the class compare? What should stay the same?"},
                {"id": "q4", "prompt": "What could children record before and after to help explain their thinking?"},
                {"id": "q5", "prompt": "What could you write on the pair's slip? Use the saucer and the chalk outline, and say which part of the child's claim still needs checking."},
            ],
        },
        {
            "id": "AA-05",
            "analystGrade": 7,
            "classroomGrade": 5,
            "subject": "English",
            "title": "Which bank is it?",
            "visits": [
                "The class makes a word list. Beside 'bank', most children draw a building where people keep money. They read the list aloud confidently.",
                "In a story a boat bumps against the bank. Four pairs draw a boat hitting a building. Another pair circles 'river' earlier in the paragraph and sketches a muddy edge. Both drawings lead to a lively discussion.",
                "The teacher adds two pictures beside 'bank'. On a matching sheet all five sampled pairs choose the river picture for 'We sat on the bank to watch fish.' Later one child explains, 'I picked it because the drawings are in the same order as the questions.' His partner points to 'fish' instead.",
                "In a new story the first line reads, 'We waited near the bank.' Before turning the page, three pupils choose the building and two choose the river. The next line reads, 'Grandfather tied the boat to a post.' One child changes her sketch. Another says she would like to keep both pictures until the story gives another clue.",
            ],
            "questions": [
                {"id": "q1", "prompt": "How did the first lesson help the children? Where did the word list fall short?"},
                {"id": "q2", "prompt": "Which story clue helped one pair?"},
                {"id": "q3", "prompt": "Design one small change to the word list that a child could use tomorrow."},
                {"id": "q4", "prompt": "Write a fresh sentence with 'bank'. What would show that a reader used a clue?"},
                {"id": "q5", "prompt": "When was it fair to keep both pictures? Explain whether the boat sentence changes your advice, using a word from the story."},
            ],
        },
        {
            "id": "AA-06",
            "analystGrade": 7,
            "classroomGrade": 5,
            "subject": "Mathematics",
            "title": "Does every garden need the same fence?",
            "visits": [
                "Groups build a 3-by-4 garden with square tiles. They count 12 tiles and trace the outside edge with string. Their drawings are clear, but two groups label both the inside and the edge '12'.",
                "On the next visit, groups arrange the same 12 tiles in a strip. One child says, 'Same tiles, same string.' Another lays yesterday's string along the new edge and runs out before reaching the starting point.",
                "A group of four makes a 2-by-6 garden and lays the old string beside it. One pupil counts only the tiles she can see along the outside. Another traces each exposed edge with a finger, counting a corner tile twice, once for each outside edge. Their drawings look identical until they add the counts.",
                "The teacher asks each pupil for advice to a gardener buying square turf and fencing. One note says 'buy 12 of both'. Another says '12 squares of turf; tell me the shape before I buy the fence'. A third gives two correct numbers for yesterday's garden without saying which number buys what.",
            ],
            "questions": [
                {"id": "q1", "prompt": "What stayed the same when the tiles moved? What changed?"},
                {"id": "q2", "prompt": "Which action helped the group see a problem with its prediction?"},
                {"id": "q3", "prompt": "What could the teacher add to the drawing task to separate the two measurements?"},
                {"id": "q4", "prompt": "Suggest a third arrangement. What should the group predict before checking?"},
                {"id": "q5", "prompt": "Choose a note to discuss with the class. What question would help its writer connect the drawing, the unit and the gardener's purchase?"},
            ],
        },
        {
            "id": "AA-07",
            "analystGrade": 7,
            "classroomGrade": 6,
            "subject": "Social Science",
            "title": "The map that turned",
            "visits": [
                "Children follow a north arrow to locate the library on a school map. Six pairs give correct directions while every map faces the board. A pupil explains, 'North is the edge nearest the board.'",
                "During the next lesson partners swap places across a table. Three pairs give opposite directions on identical maps. One pair turns its map until the gate on the page lines up with the real gate outside.",
                "The teacher puts a star on the real gate and on the map. A pair quickly lines up the stars and reaches the library. On the way back a pupil says, 'West was on my left when we started, so turning around must change west.' His partner holds the map steady and turns her body. They arrive together.",
                "Indoors, pupils receive a map of an imaginary village with a north arrow and no familiar gate. Two pupils across from each other give different answers to 'What lies east of the pond?' One rotates the sheet and changes his answer a second time. Both had reached the library outdoors.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Why could a child get the first answer right using the board?"},
                {"id": "q2", "prompt": "What did changing seats reveal? Which pair found a way to check?"},
                {"id": "q3", "prompt": "Suggest a two-minute map task classmates can do from opposite seats."},
                {"id": "q4", "prompt": "What would you look for to tell whether both partners can use the map?"},
                {"id": "q5", "prompt": "What did reaching the library tell you, and what could it have hidden? Use the village map to suggest a check one pupil could do alone."},
            ],
        },
        {
            "id": "AA-08",
            "analystGrade": 7,
            "classroomGrade": 5,
            "subject": "Hindi",
            "title": "Whose voice tells the story?",
            "visits": [
                "Four pupils read a Hindi dialogue aloud. The listeners laugh at the right moments. Afterwards several children assign a line to the wrong character. One reader says she knew whose turn it was because of the order of the chairs.",
                "At the next lesson the teacher reads a new dialogue alone. Partners underline words that suggest who is speaking. Some spot a family title in one line. Others say two lines could belong to either character and disagree politely.",
                "Partners rehearse a new exchange. One line says, 'Dadi, aap meri jagah baithiye.' Two listeners hear 'Dadi' and label her as the speaker. A third says the speaker is offering Dadi a seat. The partners read it again, this time looking towards the person they are talking to. More hands go up.",
                "For an individual slip the teacher removes the names from a short scene: 'Come in, the door is open.' 'I have brought your book back.' One pupil writes 'visitor' beside the second line and underlines 'brought'. Another invents names for both characters but gives no reason. The teacher wants to keep the pleasure of acting the lines aloud.",
            ],
            "questions": [
                {"id": "q1", "prompt": "What did the laughter tell you? What did it leave uncertain?"},
                {"id": "q2", "prompt": "Which clue came from the writing and which came from the seating?"},
                {"id": "q3", "prompt": "Suggest one change that keeps the reading enjoyable and helps listeners follow the speakers."},
                {"id": "q4", "prompt": "Pick one question to ask after a fresh dialogue. What would a convincing answer include?"},
                {"id": "q5", "prompt": "What could the teacher learn from the individual slips that the acted scene did not reveal? Suggest a question that still leaves room for an imaginative answer."},
            ],
        },
        {
            "id": "AA-09",
            "analystGrade": 8,
            "classroomGrade": 6,
            "subject": "Science",
            "title": "A fair race between two ice cubes?",
            "visits": [
                "One group puts a small ice cube on a metal plate in sunshine and a large cube on a plastic lid in shade. The small cube melts first. The group writes, 'Metal melts ice faster.' Their table clearly records the finishing order.",
                "Later, another group uses equal cubes in the same room but starts its timer after the first cube is in place. Both groups are confident. A pupil asks whether their evidence settles the question about the surface.",
                "Four groups use equal cubes and start together. Two plates have just come from a cupboard beside a sunny window. The other plates have been on the bench since morning. A pupil records 'melted' when the cube starts sliding. Another waits until there is no solid ice left. The four results go on the same wall chart.",
                "For the last lesson there are six equal cubes, one metal plate and one plastic lid. The school wants a worksheet that fits a single period. A group proposes six races and averaging all the times. Another wants fewer races with both surfaces ready before each start. The teacher also asks exactly when pupils should stop timing.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Which statement can the first group's table support? Give one claim it cannot settle."},
                {"id": "q2", "prompt": "Compare the two attempts. What did the second group improve, and what still matters?"},
                {"id": "q3", "prompt": "Design one classroom comparison with available materials and a fair timing rule."},
                {"id": "q4", "prompt": "What result would make you repeat the test before recommending a change to the worksheet?"},
                {"id": "q5", "prompt": "Write the test instruction you would actually print with these supplies. Explain one choice that would make two groups' results easier to compare."},
            ],
        },
        {
            "id": "AA-10",
            "analystGrade": 9,
            "classroomGrade": 7,
            "subject": "Mathematics",
            "title": "When doubling a recipe stops working",
            "visits": [
                "Pupils double a drink recipe from four glasses to eight. On six sampled sheets every quantity is correct. The next item asks for six glasses. Four sheets add two spoons to every ingredient because the number of glasses went up by two.",
                "In the following lesson, pupils build the six-glass recipe with measuring cups. Three of those four pupils get it right in pairs. When the cups are put away, one says, 'I followed my partner.' Another explains how to make two glasses first.",
                "The next practice sheet shows four glasses using eight spoons of syrup and twelve spoons of water. For six glasses one pupil writes '12 and 16'. His notes say 'half of eight is four; add four to both'. A second pupil writes '12 and 18' and draws three batches of two glasses. Both describe their method as 'adding half'.",
                "On Friday pupils scale a recipe down to three glasses. In a quick vote, most prefer a one-glass table. Yet one pupil who filled the table correctly cannot explain why every ingredient must change together. The teacher can put either a comparison of two pupils' methods or one more completed table on Monday's warm-up slide.",
            ],
            "questions": [
                {"id": "q1", "prompt": "What did the doubling question hide? Use evidence from both visits."},
                {"id": "q2", "prompt": "Give two possible reasons for the improved pair answers. Which evidence would distinguish them?"},
                {"id": "q3", "prompt": "Draft one example to bridge the cups and the written recipe."},
                {"id": "q4", "prompt": "Design an individual check with a new number of glasses. How would its answers guide the next lesson?"},
                {"id": "q5", "prompt": "Choose Monday's warm-up and write its actual prompt. What difference between pupils' answers would influence what the teacher does next?"},
            ],
        },
        {
            "id": "AA-11",
            "analystGrade": 11,
            "classroomGrade": 8,
            "subject": "Science",
            "title": "A circuit that works on paper",
            "visits": [
                "In a class of 24, twenty pupils correctly trace a closed loop on a circuit diagram. At six practical stations, only two groups light a bulb. Some groups connect both wires to the same terminal. At another table a pupil wonders whether the cell is flat.",
                "On the next visit, the teacher provides a labelled photograph. Four groups now light a bulb, but two also received fresh cells. At one successful station a single pupil made every connection while the others recorded the result.",
                "The teacher checks the equipment and swaps jobs within each group. This time five groups light a bulb. On eight individual cards, six pupils can mark both bulb contacts on a photograph. Only three of those six can sketch a complete route from the cell through the bulb and back. One writes, 'I memorised which places the clips go.'",
                "On the last visit the teacher rotates the bulb holder and lays out the wires differently. One pupil first draws the route and then connects it successfully. Another recreates yesterday's layout and asks for a replacement cell. At the next lesson there will be one kit per group and eight minutes for a check. Leadership wants to know whether to buy more kits or redesign the activity.",
            ],
            "questions": [
                {"id": "q1", "prompt": "Separate what the individual diagrams and the group results tell you. Cite a number from each."},
                {"id": "q2", "prompt": "Give two plausible reasons for the improvement. What evidence is missing?"},
                {"id": "q3", "prompt": "Propose a change to the practical sheet and a way to check the equipment fairly."},
                {"id": "q4", "prompt": "What brief individual task would reveal whether pupils can connect the diagram to real parts? State what result would change your recommendation."},
                {"id": "q5", "prompt": "What would you recommend doing first with the eight minutes? Explain what individual evidence would justify changing the activity and what would warrant checking the kits again."},
            ],
        },
        {
            "id": "AA-12",
            "analystGrade": 12,
            "classroomGrade": 9,
            "subject": "Social Science",
            "title": "Two sources, one confident answer",
            "visits": [
                "In a history class, 18 of 24 pupils quote a textbook paragraph accurately when explaining why a protest grew. In six sampled notebooks, five accounts use the same reason. The textbook activity asks for one cause and provides space for two lines.",
                "During the next lesson pupils compare a newspaper report with a participant's recollection. Four of six groups identify a disagreement. In individual exit notes, eight of 24 explain how the writer's position might shape an account. Several others choose whichever source gives more detail. The activity took most of the lesson.",
                "In a fresh extract, a reporter describes a crowded meeting and a participant remembers who spoke first. One group treats these as contradictory statements. Another asks whether both accounts could be true. In four individual paragraphs that mention the writers' positions, only one pupil quotes a detail showing why that position matters for this particular claim.",
                "At a planning meeting, one teacher proposes adding more sources to every chapter. Another proposes changing one question beneath the existing pair of sources. The timetable allows a single ten-minute pilot. Next week a different class studies the same topic, but its pupils have already practised source comparison in English. Leadership asks what would count as enough evidence to extend the pilot.",
            ],
            "questions": [
                {"id": "q1", "prompt": "What do the three counts actually measure? Which comparisons would be misleading?"},
                {"id": "q2", "prompt": "How might the task wording, the sources or the available time influence the responses? Identify evidence you would need."},
                {"id": "q3", "prompt": "With ten minutes available, propose one curriculum change that preserves factual accuracy and gives pupils practice weighing evidence."},
                {"id": "q4", "prompt": "Draft a follow-up prompt and two signs of a strong individual answer. What finding would lead you to revise your proposal?"},
                {"id": "q5", "prompt": "Write a short recommendation to leadership. Include one feasible comparison, one reason an apparent gain could mislead, and a finding that would make you revise your recommendation."},
            ],
        },
    ],
}

# Clearly labelled test-fixture board resources simulating existing Eurotools Grade 10 & 12 routes
FIXTURE_BOARD_RESOURCES = {
    10: [
        {"title": "Grade 10 Mathematics — Board Sample Papers & Marking Schemes (2026-27)", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
        {"title": "Grade 10 Science — Practical & Competency Question Bank", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
        {"title": "Grade 10 Social Science — Map Work & Source-Based Revision Notes", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
    ],
    12: [
        {"title": "Grade 12 Physics — Derivations & Case-Study Compendium", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
        {"title": "Grade 12 Chemistry — Organic Conversions & Numericals Set", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
        {"title": "Grade 12 Mathematics — Calculus & Vectors Past Paper Archive", "category": "Board Exam Prep", "note": "Existing Eurotools fixture resource"},
    ],
}

# Clearly labelled fictional test-fixture roster covering every role + overlapping multi-role accounts
FIXTURE_ROSTER = [
    # Leadership (Academic Head + Presidents + General Secretaries)
    {
        "person_id": "PER-AH-01",
        "sr_number": "EIS-STAFF-001",
        "council_id": "sumit.kumar",
        "full_name": "Sumit Kumar",
        "email": "sumit.kumar@eis-sikar.example.edu",
        "is_backend_operator": True,
        "roles": [{"role_code": "academic_head", "cell": "Leadership", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-PR-01",
        "sr_number": "EIS-2026-0002",
        "council_id": "pres.aarav",
        "full_name": "Aarav Rathore",
        "email": "aarav.rathore@eis-sikar.example.edu",
        "roles": [{"role_code": "president", "cell": "Leadership", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-GS-01",
        "sr_number": "EIS-2026-0003",
        "council_id": "gs.ananya",
        "full_name": "Ananya Shekhawat",
        "email": "ananya.shekhawat@eis-sikar.example.edu",
        "roles": [{"role_code": "general_sec", "cell": "Leadership", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-GS-02",
        "sr_number": "EIS-2026-0004",
        "council_id": "gs.kabir",
        "full_name": "Kabir Verma",
        "email": "kabir.verma@eis-sikar.example.edu",
        "roles": [{"role_code": "general_sec", "cell": "Leadership", "grade": None, "section": None}],
    },
    # Student Support Secretaries (2)
    {
        "person_id": "PER-SSS-01",
        "sr_number": "EIS-2026-0101",
        "council_id": "ss.sec1",
        "full_name": "Diya Choudhary",
        "email": "diya.choudhary@eis-sikar.example.edu",
        "roles": [{"role_code": "student_support_sec", "cell": "Student Support", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-SSS-02",
        "sr_number": "EIS-2026-0102",
        "council_id": "ss.sec2",
        "full_name": "Rohan Jakhar",
        "email": "rohan.jakhar@eis-sikar.example.edu",
        "roles": [{"role_code": "student_support_sec", "cell": "Student Support", "grade": None, "section": None}],
    },
    # Academic Resource Secretaries (2)
    {
        "person_id": "PER-ARS-01",
        "sr_number": "EIS-2026-0201",
        "council_id": "res.sec1",
        "full_name": "Meera Sharma",
        "email": "meera.sharma@eis-sikar.example.edu",
        "roles": [{"role_code": "resource_sec", "cell": "Academic Resource", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-ARS-02",
        "sr_number": "EIS-2026-0202",
        "council_id": "res.sec2",
        "full_name": "Vivaan Joshi",
        "email": "vivaan.joshi@eis-sikar.example.edu",
        "roles": [{"role_code": "resource_sec", "cell": "Academic Resource", "grade": None, "section": None}],
    },
    # Research and Insights Secretaries (2)
    {
        "person_id": "PER-RIS-01",
        "sr_number": "EIS-2026-0301",
        "council_id": "ri.sec1",
        "full_name": "Ishita Agarwal",
        "email": "ishita.agarwal@eis-sikar.example.edu",
        "roles": [{"role_code": "research_sec", "cell": "Research and Insights", "grade": None, "section": None}],
    },
    {
        "person_id": "PER-RIS-02",
        "sr_number": "EIS-2026-0302",
        "council_id": "ri.sec2",
        "full_name": "Devansh Pareek",
        "email": "devansh.pareek@eis-sikar.example.edu",
        "roles": [{"role_code": "research_sec", "cell": "Research and Insights", "grade": None, "section": None}],
    },
    # Representatives (including combined Grade Rep + Class Rep for own section, plus standalone Class Reps)
    {
        "person_id": "PER-REP-7G",
        "sr_number": "EIS-2026-0401",
        "council_id": "rep.g7",
        "full_name": "Kavya Meena",
        "email": "kavya.meena@eis-sikar.example.edu",
        "roles": [
            {"role_code": "grade_rep", "cell": "Representatives", "grade": 7, "section": "A"},
            {"role_code": "class_rep", "cell": "Representatives", "grade": 7, "section": "A"},
        ],
    },
    {
        "person_id": "PER-REP-7B",
        "sr_number": "EIS-2026-0402",
        "council_id": "rep.7b",
        "full_name": "Arjun Saini",
        "email": "arjun.saini@eis-sikar.example.edu",
        "roles": [{"role_code": "class_rep", "cell": "Representatives", "grade": 7, "section": "B"}],
    },
    {
        "person_id": "PER-REP-8G",
        "sr_number": "EIS-2026-0403",
        "council_id": "rep.g8",
        "full_name": "Nisha Bajiya",
        "email": "nisha.bajiya@eis-sikar.example.edu",
        "roles": [
            {"role_code": "grade_rep", "cell": "Representatives", "grade": 8, "section": "A"},
            {"role_code": "class_rep", "cell": "Representatives", "grade": 8, "section": "A"},
        ],
    },
    # Mentors (including multi-role Mentor + Content Curator!)
    {
        "person_id": "PER-MEN-01",
        "sr_number": "EIS-2026-0501",
        "council_id": "mentor.1",
        "full_name": "Aditya Mahajan",
        "email": "aditya.mahajan@eis-sikar.example.edu",
        "roles": [
            {"role_code": "mentor", "cell": "Student Support", "grade": 11, "section": "A"},
            {"role_code": "curator", "cell": "Academic Resource", "grade": 11, "section": "A"},
        ],
    },
    {
        "person_id": "PER-MEN-02",
        "sr_number": "EIS-2026-0502",
        "council_id": "mentor.2",
        "full_name": "Sanya Khandelwal",
        "email": "sanya.khandelwal@eis-sikar.example.edu",
        "roles": [{"role_code": "mentor", "cell": "Student Support", "grade": 10, "section": "A"}],
    },
    # Content Curators
    {
        "person_id": "PER-CUR-01",
        "sr_number": "EIS-2026-0601",
        "council_id": "curator.1",
        "full_name": "Pranav Dhaka",
        "email": "pranav.dhaka@eis-sikar.example.edu",
        "roles": [{"role_code": "curator", "cell": "Academic Resource", "grade": 9, "section": "A"}],
    },
    # 12 Academic Analysts matching the exact grade distribution (2x G6, 6x G7, 1x G8, 1x G9, 1x G11, 1x G12)
    {"person_id": "PER-ANA-01", "sr_number": "EIS-2026-0701", "council_id": "analyst.01", "full_name": "Riya Bansal", "email": "riya.bansal@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 6, "section": "A"}]},
    {"person_id": "PER-ANA-02", "sr_number": "EIS-2026-0702", "council_id": "analyst.02", "full_name": "Kunal Tanwar", "email": "kunal.tanwar@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 6, "section": "B"}]},
    {"person_id": "PER-ANA-03", "sr_number": "EIS-2026-0703", "council_id": "analyst.03", "full_name": "Tanvi Goyal", "email": "tanvi.goyal@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "A"}]},
    {"person_id": "PER-ANA-04", "sr_number": "EIS-2026-0704", "council_id": "analyst.04", "full_name": "Yashvardhan Singh", "email": "yash.singh@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "B"}]},
    {"person_id": "PER-ANA-05", "sr_number": "EIS-2026-0705", "council_id": "analyst.05", "full_name": "Palak Kulhari", "email": "palak.kulhari@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "C"}]},
    {"person_id": "PER-ANA-06", "sr_number": "EIS-2026-0706", "council_id": "analyst.06", "full_name": "Harshit Ola", "email": "harshit.ola@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "A"}]},
    {"person_id": "PER-ANA-07", "sr_number": "EIS-2026-0707", "council_id": "analyst.07", "full_name": "Aashi Jangid", "email": "aashi.jangid@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "B"}]},
    {"person_id": "PER-ANA-08", "sr_number": "EIS-2026-0708", "council_id": "analyst.08", "full_name": "Naman Tailor", "email": "naman.tailor@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 7, "section": "C"}]},
    {"person_id": "PER-ANA-09", "sr_number": "EIS-2026-0709", "council_id": "analyst.09", "full_name": "Shruti Purohit", "email": "shruti.purohit@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 8, "section": "A"}]},
    # Multi-role Analyst + Mentor!
    {
        "person_id": "PER-ANA-10",
        "sr_number": "EIS-2026-0710",
        "council_id": "analyst.10",
        "full_name": "Manan Kumawat",
        "email": "manan.kumawat@eis-sikar.example.edu",
        "roles": [
            {"role_code": "analyst", "cell": "Research and Insights", "grade": 9, "section": "A"},
            {"role_code": "mentor", "cell": "Student Support", "grade": 9, "section": "A"},
        ],
    },
    {"person_id": "PER-ANA-11", "sr_number": "EIS-2026-0711", "council_id": "analyst.11", "full_name": "Vanshika Modi", "email": "vanshika.modi@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 11, "section": "A"}]},
    {"person_id": "PER-ANA-12", "sr_number": "EIS-2026-0712", "council_id": "analyst.12", "full_name": "Siddharth Bhardwaj", "email": "siddharth.b@eis-sikar.example.edu", "roles": [{"role_code": "analyst", "cell": "Research and Insights", "grade": 12, "section": "A"}]},
]

FIXTURE_CURRICULUM_ROWS = [
    {"row_id": "CUR-7M-1-1", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 1, "chapter_title": "Integers", "concept": "Properties of addition and multiplication", "views": 12},
    {"row_id": "CUR-7M-1-2", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 1, "chapter_title": "Integers", "concept": "Division of integers and word problems", "views": 8},
    {"row_id": "CUR-7M-2-1", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 2, "chapter_title": "Fractions", "concept": "Comparing and ordering fractions", "views": 15},
    {"row_id": "CUR-7M-2-2", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 2, "chapter_title": "Fractions", "concept": "Multiplying fractions with area models", "views": 10},
    {"row_id": "CUR-7M-2-3", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 2, "chapter_title": "Fractions", "concept": "Dividing fractions and reciprocals", "views": 9},
    {"row_id": "CUR-7M-3-1", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 1", "chapter_order": 3, "chapter_title": "Decimals", "concept": "Place value and decimal multiplication", "views": 7},
    {"row_id": "CUR-7M-P2-1", "year": "2026-27", "grade": 7, "subject": "Mathematics", "book": "Mathematics Part 2", "chapter_order": 1, "chapter_title": "Simple Equations", "concept": "Balancing equations", "views": 11},
    {"row_id": "CUR-8S-1-1", "year": "2026-27", "grade": 8, "subject": "Science", "book": "Science Explorer", "chapter_order": 1, "chapter_title": "Crop Production and Management", "concept": "", "views": 5},
    {"row_id": "CUR-8S-2-1", "year": "2026-27", "grade": 8, "subject": "Science", "book": "Science Explorer", "chapter_order": 2, "chapter_title": "Microorganisms: Friend and Foe", "concept": "Useful microbes in daily life", "views": 6},
]


def seed_induction_cases(conn: sqlite3.Connection, config: PortalConfig) -> int:
    """Idempotently seed all 12 induction cases by stable ID."""
    now = utc_now_iso()
    count = 0
    for c in ANALYST_CASES_PORTAL["cases"]:
        existing = conn.execute("SELECT case_id, case_version FROM induction_cases WHERE case_id = ?", (c["id"],)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE induction_cases
                SET batch_title = ?, analyst_grade = ?, classroom_grade = ?, subject = ?,
                    title = ?, visits_json = ?, questions_json = ?, instructions = ?,
                    release_date = ?, due_date = ?, cutoff_iso = ?, max_words_per_answer = ?,
                    updated_at = ?
                WHERE case_id = ?
                """,
                (
                    ANALYST_CASES_PORTAL["title"],
                    c["analystGrade"],
                    c["classroomGrade"],
                    c["subject"],
                    c["title"],
                    json.dumps(c["visits"]),
                    json.dumps(c["questions"]),
                    ANALYST_CASES_PORTAL["studentInstructions"],
                    ANALYST_CASES_PORTAL["releaseDate"],
                    ANALYST_CASES_PORTAL["dueDate"],
                    config.induction_cutoff_iso,
                    ANALYST_CASES_PORTAL["maxWordsPerAnswer"],
                    now,
                    c["id"],
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO induction_cases (
                    case_id, batch_title, analyst_grade, classroom_grade, subject, title,
                    visits_json, questions_json, instructions, release_date, due_date,
                    cutoff_iso, max_words_per_answer, case_version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    c["id"],
                    ANALYST_CASES_PORTAL["title"],
                    c["analystGrade"],
                    c["classroomGrade"],
                    c["subject"],
                    c["title"],
                    json.dumps(c["visits"]),
                    json.dumps(c["questions"]),
                    ANALYST_CASES_PORTAL["studentInstructions"],
                    ANALYST_CASES_PORTAL["releaseDate"],
                    ANALYST_CASES_PORTAL["dueDate"],
                    config.induction_cutoff_iso,
                    ANALYST_CASES_PORTAL["maxWordsPerAnswer"],
                    now,
                    now,
                ),
            )
            count += 1
    return count


def seed_roster_fixtures(conn: sqlite3.Connection, academic_year: str, default_password: str = "Council@2026") -> int:
    """Idempotently seed fictional multi-role test roster, preserving person_id and existing credentials."""
    now = utc_now_iso()
    inserted = 0
    pw_hash = hash_password(default_password)
    for entry in FIXTURE_ROSTER:
        existing = conn.execute(
            "SELECT person_id FROM persons WHERE person_id = ? OR sr_number = ? OR council_id = ?",
            (entry["person_id"], entry["sr_number"], entry["council_id"]),
        ).fetchone()
        if existing:
            person_id = existing["person_id"]
            conn.execute(
                """
                UPDATE persons
                SET full_name = ?, email = ?, is_backend_operator = ?, updated_at = ?
                WHERE person_id = ?
                """,
                (
                    entry["full_name"],
                    entry["email"],
                    1 if entry.get("is_backend_operator") else 0,
                    now,
                    person_id,
                ),
            )
        else:
            person_id = entry["person_id"]
            conn.execute(
                """
                INSERT INTO persons (
                    person_id, sr_number, council_id, full_name, email, photo_url,
                    password_hash, is_active, is_backend_operator, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '', ?, 1, ?, ?, ?)
                """,
                (
                    person_id,
                    entry["sr_number"],
                    entry["council_id"],
                    entry["full_name"],
                    entry["email"],
                    pw_hash,
                    1 if entry.get("is_backend_operator") else 0,
                    now,
                    now,
                ),
            )
            inserted += 1

        for idx, role in enumerate(entry["roles"], start=1):
            grade_val = role["grade"]
            section_val = role["section"]
            # SQLite treats NULLs as distinct in UNIQUE constraints; check explicitly for idempotency
            existing_role = conn.execute(
                """
                SELECT assignment_id FROM role_assignments
                WHERE person_id = ? AND academic_year = ? AND role_code = ?
                  AND COALESCE(grade, -1) = COALESCE(?, -1)
                  AND COALESCE(section, '') = COALESCE(?, '')
                """,
                (person_id, academic_year, role["role_code"], grade_val, section_val),
            ).fetchone()
            if not existing_role:
                conn.execute(
                    """
                    INSERT INTO role_assignments (
                        assignment_id, person_id, academic_year, role_code, cell,
                        grade, section, is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        f"RA-{person_id}-{role['role_code']}-{idx}",
                        person_id,
                        academic_year,
                        role["role_code"],
                        role["cell"],
                        grade_val,
                        section_val,
                        now,
                        now,
                    ),
                )
    return inserted


def seed_curriculum_fixtures(conn: sqlite3.Connection) -> None:
    """Idempotently seed fixture curriculum rows for development exploration."""
    from council_portal.services.curriculum_service import apply_curriculum_rows

    apply_curriculum_rows(
        conn=conn,
        rows=FIXTURE_CURRICULUM_ROWS,
        actor_person_id="PER-AH-01",
        source_name="fixture_curriculum_2026_27.csv",
        mapping={
            "row_id": "row_id",
            "year": "year",
            "grade": "grade",
            "subject": "subject",
            "book": "book",
            "chapter_order": "chapter_order",
            "chapter_title": "chapter_title",
            "concept": "concept",
            "views": "views",
        },
    )


def seed_all(conn: sqlite3.Connection, config: PortalConfig, include_fixtures: bool = True) -> dict[str, int]:
    cases_added = seed_induction_cases(conn, config)
    roster_added = 0
    if include_fixtures:
        roster_added = seed_roster_fixtures(conn, config.academic_year)
        seed_curriculum_fixtures(conn)
    return {"cases_added": cases_added, "roster_added": roster_added}
