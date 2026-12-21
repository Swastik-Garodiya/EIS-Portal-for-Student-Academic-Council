"""Starter question bank for the Basic Tutor Test.

Each question checks a basic concept from one grade (NCERT/CBSE syllabus). A student in
Grade G is tested on concepts from Grades G-4 to G-1, the classes they would tutor.
Rows are (topic, question, correct answer, wrong answer, wrong answer, wrong answer);
options are shuffled for every attempt. Teachers add more questions in the portal.
"""

SUBJECTS = ("Mathematics", "Science", "English", "Social Science")

STARTER = {
    "Mathematics": {
        3: [
            ("Place value", "What is the place value of 7 in 4,729?", "700", "7", "70", "7,000"),
            ("Addition", "456 + 237 = ?", "693", "683", "793", "619"),
            ("Multiplication", "6 × 8 = ?", "48", "42", "54", "56"),
            ("Measurement", "How many centimetres make 1 metre?", "100", "10", "1,000", "60"),
            ("Time", "How many minutes are there in 1 hour?", "60", "100", "30", "24"),
        ],
        4: [
            ("Fractions", "Which fraction is shaded if 3 of 4 equal parts are shaded?", "3/4", "1/4", "4/3", "3/7"),
            ("Division", "84 ÷ 4 = ?", "21", "22", "24", "20"),
            ("Geometry", "How many sides does a hexagon have?", "6", "5", "7", "8"),
            ("Money", "How many paise make ₹1?", "100", "10", "50", "1,000"),
            ("Perimeter", "What is the perimeter of a square with side 5 cm?", "20 cm", "25 cm", "10 cm", "15 cm"),
        ],
        5: [
            ("Decimals", "Which is the largest: 0.5, 0.45, 0.405 or 0.054?", "0.5", "0.45", "0.405", "0.054"),
            ("Factors", "Which of these is a factor of 36?", "9", "7", "5", "11"),
            ("Area", "Area of a rectangle 8 cm long and 3 cm wide is", "24 sq cm", "22 sq cm", "11 sq cm", "16 sq cm"),
            ("Angles", "An angle of exactly 90° is called a", "right angle", "acute angle", "obtuse angle", "straight angle"),
            ("Fractions", "1/2 + 1/4 = ?", "3/4", "2/6", "1/6", "2/4"),
        ],
        6: [
            ("Integers", "(−7) + 3 = ?", "−4", "4", "−10", "10"),
            ("HCF and LCM", "What is the LCM of 4 and 6?", "12", "24", "2", "10"),
            ("Prime numbers", "Which of these is a prime number?", "29", "21", "27", "33"),
            ("Ratio", "The ratio 12 : 18 in simplest form is", "2 : 3", "3 : 2", "4 : 6", "6 : 9"),
            ("Algebra", "If x + 5 = 12, then x = ?", "7", "17", "5", "6"),
        ],
        7: [
            ("Integers", "(−4) × (−5) = ?", "20", "−20", "9", "−9"),
            ("Percentage", "25% of 80 is", "20", "25", "32", "40"),
            ("Triangles", "The angles of a triangle add up to", "180°", "90°", "360°", "270°"),
            ("Linear equations", "Solve 3x = 21", "x = 7", "x = 18", "x = 24", "x = 63"),
            ("Rational numbers", "Which of these equals 2/3?", "4/6", "3/2", "2/6", "6/4"),
        ],
        8: [
            ("Squares and roots", "What is the square root of 144?", "12", "14", "72", "11"),
            ("Exponents", "2³ × 2² = ?", "2⁵", "2⁶", "4⁵", "2¹"),
            ("Mensuration", "Volume of a cube of side 3 cm is", "27 cubic cm", "9 cubic cm", "18 cubic cm", "54 cubic cm"),
            ("Algebraic identities", "(a + b)² = ?", "a² + 2ab + b²", "a² + b²", "a² − 2ab + b²", "2a + 2b"),
            ("Quadrilaterals", "The angles of a quadrilateral add up to", "360°", "180°", "540°", "270°"),
        ],
        9: [
            ("Number systems", "Which of these is an irrational number?", "√2", "√9", "0.25", "3/7"),
            ("Polynomials", "What is the degree of 4x³ + 2x − 7?", "3", "1", "4", "7"),
            ("Coordinate geometry", "The point (0, 5) lies on the", "y-axis", "x-axis", "origin", "first quadrant only"),
            ("Triangles", "In a right triangle with legs 3 and 4, the hypotenuse is", "5", "7", "6", "25"),
            ("Statistics", "The mean of 2, 4, 6, 8 is", "5", "4", "6", "20"),
        ],
        10: [
            ("Quadratic equations", "The roots of x² − 5x + 6 = 0 are", "2 and 3", "−2 and −3", "1 and 6", "−1 and 6"),
            ("Arithmetic progressions", "The next term of 3, 7, 11, 15, … is", "19", "18", "20", "21"),
            ("Trigonometry", "sin 30° = ?", "1/2", "√3/2", "1", "0"),
            ("Probability", "Probability of getting a head when a fair coin is tossed", "1/2", "1", "0", "1/4"),
            ("Circles", "A tangent to a circle is ____ to the radius at the point of contact.", "perpendicular", "parallel", "equal", "at 45°"),
        ],
    },
    "Science": {
        3: [
            ("Plants", "Which part of a plant makes food?", "Leaf", "Root", "Stem", "Flower"),
            ("Animals", "Which animal lays eggs?", "Hen", "Cow", "Dog", "Goat"),
            ("Water", "Water turns into ice when it is", "cooled", "heated", "stirred", "poured"),
            ("Our body", "Which organ helps us see?", "Eyes", "Ears", "Nose", "Tongue"),
            ("Food", "Which of these gives us protein?", "Pulses", "Sugar", "Butter", "Rice"),
        ],
        4: [
            ("Teeth", "Which teeth are used for cutting food?", "Incisors", "Molars", "Canines", "Premolars"),
            ("Plants", "Plants take in water through their", "roots", "leaves", "flowers", "fruits"),
            ("Air", "Which gas do we breathe in to stay alive?", "Oxygen", "Carbon dioxide", "Nitrogen", "Hydrogen"),
            ("Animals", "A frog can live both on land and in water. It is an", "amphibian", "reptile", "mammal", "insect"),
            ("Matter", "Which of these is a liquid?", "Milk", "Stone", "Air", "Wood"),
        ],
        5: [
            ("Solar system", "Which planet is closest to the Sun?", "Mercury", "Venus", "Earth", "Mars"),
            ("Health", "Which vitamin do we get from sunlight?", "Vitamin D", "Vitamin A", "Vitamin C", "Vitamin K"),
            ("Germination", "Seeds need water, air and ____ to germinate.", "warmth", "soil", "fertiliser", "darkness"),
            ("Skeleton", "Which bone protects the brain?", "Skull", "Ribs", "Spine", "Femur"),
            ("Magnets", "The ends of a magnet are called its", "poles", "edges", "corners", "centres"),
        ],
        6: [
            ("Food components", "Iodine solution turns blue-black when it finds", "starch", "protein", "fat", "vitamin C"),
            ("Separation", "Salt is obtained from sea water by", "evaporation", "filtration", "sieving", "winnowing"),
            ("Motion", "The motion of a swinging pendulum is", "periodic motion", "straight-line motion", "circular motion", "no motion"),
            ("Electricity", "Which of these is a good conductor of electricity?", "Copper", "Rubber", "Plastic", "Wood"),
            ("Light", "A shadow is formed when an ____ object blocks light.", "opaque", "transparent", "shiny", "luminous"),
        ],
        7: [
            ("Nutrition in plants", "Photosynthesis needs carbon dioxide, water, chlorophyll and", "sunlight", "oxygen", "soil", "glucose"),
            ("Acids and bases", "Blue litmus turns red in", "an acid", "a base", "water", "salt solution"),
            ("Heat", "Heat travels through a metal spoon by", "conduction", "convection", "radiation", "reflection"),
            ("Respiration", "Breaking down glucose without oxygen is called", "anaerobic respiration", "aerobic respiration", "photosynthesis", "digestion"),
            ("Motion", "Speed = ?", "distance ÷ time", "time ÷ distance", "distance × time", "mass × time"),
        ],
        8: [
            ("Cells", "Which part controls the activities of a cell?", "Nucleus", "Cell wall", "Cytoplasm", "Vacuole"),
            ("Force", "Pressure = ?", "force ÷ area", "area ÷ force", "force × area", "mass × area"),
            ("Microorganisms", "Curd is made from milk by", "bacteria", "viruses", "algae", "protozoa"),
            ("Sound", "Sound cannot travel through", "vacuum", "water", "air", "steel"),
            ("Combustion", "The lowest temperature at which a substance catches fire is its", "ignition temperature", "boiling point", "melting point", "flash heat"),
        ],
        9: [
            ("Matter", "Change of a solid directly into a gas is called", "sublimation", "evaporation", "condensation", "melting"),
            ("Atoms", "The chemical symbol of sodium is", "Na", "S", "So", "Sd"),
            ("Motion", "The SI unit of acceleration is", "m/s²", "m/s", "N", "kg m/s"),
            ("Gravitation", "The acceleration due to gravity on Earth is about", "9.8 m/s²", "98 m/s²", "1.6 m/s²", "0.98 m/s²"),
            ("Tissues", "Which tissue carries water in plants?", "Xylem", "Phloem", "Epidermis", "Cork"),
        ],
        10: [
            ("Chemical reactions", "Rusting of iron is an example of", "oxidation", "reduction", "neutralisation", "decomposition"),
            ("Acids and bases", "A solution with pH 2 is", "strongly acidic", "neutral", "strongly basic", "weakly basic"),
            ("Electricity", "Ohm's law: V = ?", "IR", "I/R", "R/I", "I + R"),
            ("Light", "The image formed by a plane mirror is", "virtual and upright", "real and inverted", "real and upright", "virtual and inverted"),
            ("Life processes", "Which blood vessels carry blood away from the heart?", "Arteries", "Veins", "Capillaries", "Nerves"),
        ],
    },
    "English": {
        3: [
            ("Nouns", "Which word is a noun? 'The dog ran fast.'", "dog", "ran", "fast", "the"),
            ("Opposites", "What is the opposite of 'hot'?", "cold", "warm", "big", "wet"),
            ("Plurals", "The plural of 'box' is", "boxes", "boxs", "boxies", "box"),
            ("Articles", "Fill in: I saw ___ elephant.", "an", "a", "the a", "no article"),
            ("Verbs", "Which word is an action word?", "jump", "happy", "table", "blue"),
        ],
        4: [
            ("Pronouns", "Choose the pronoun: 'Riya lost her pen.'", "her", "Riya", "lost", "pen"),
            ("Adjectives", "Which word describes the noun? 'a tall tree'", "tall", "tree", "a", "none"),
            ("Past tense", "The past tense of 'go' is", "went", "goed", "gone", "going"),
            ("Punctuation", "Which mark ends a question?", "?", ".", "!", ","),
            ("Synonyms", "A word that means the same as 'big' is", "large", "tiny", "short", "thin"),
        ],
        5: [
            ("Conjunctions", "Fill in: I was tired, ___ I went to sleep.", "so", "but", "or", "because"),
            ("Prepositions", "The cat is hiding ___ the bed.", "under", "at", "of", "for"),
            ("Subject and verb", "Choose the correct verb: She ___ to school every day.", "goes", "go", "going", "gone"),
            ("Comparison", "The comparative form of 'good' is", "better", "gooder", "best", "more good"),
            ("Homophones", "Choose the right word: I can ___ the birds singing.", "hear", "here", "hare", "hair"),
        ],
        6: [
            ("Adverbs", "Find the adverb: 'He spoke softly.'", "softly", "He", "spoke", "none"),
            ("Tenses", "'She is reading a book.' is in the", "present continuous tense", "simple past tense", "simple present tense", "future tense"),
            ("Kinds of sentences", "'Shut the door.' is a", "command (imperative)", "question", "exclamation", "statement of fact"),
            ("Prefixes", "Which prefix makes the opposite of 'happy'?", "un-", "dis-", "im-", "re-"),
            ("Collective nouns", "A ___ of cows", "herd", "flock", "swarm", "pack"),
        ],
        7: [
            ("Active and passive", "Passive of 'Ravi wrote a letter':", "A letter was written by Ravi.", "A letter is written by Ravi.", "Ravi was written a letter.", "A letter has wrote Ravi."),
            ("Modals", "You ___ wear a helmet while riding. (it is a rule)", "must", "might", "could", "would"),
            ("Figures of speech", "'As brave as a lion' is a", "simile", "metaphor", "personification", "alliteration"),
            ("Tenses", "By next year she ___ her course.", "will have finished", "finished", "has finished", "finishes"),
            ("Vocabulary", "'Enormous' means", "very large", "very small", "very fast", "very old"),
        ],
        8: [
            ("Reported speech", "He said, 'I am busy.' In reported speech:", "He said that he was busy.", "He said that I am busy.", "He says he is busy.", "He said that he is been busy."),
            ("Clauses", "In 'I know that you are right', the clause 'that you are right' is a", "noun clause", "adverb clause", "adjective clause", "phrase"),
            ("Figures of speech", "'The wind whispered through the trees' is an example of", "personification", "simile", "hyperbole", "irony"),
            ("Determiners", "There isn't ___ milk left.", "much", "many", "few", "a few"),
            ("Letter writing", "A formal letter usually ends with", "Yours sincerely / Yours faithfully", "Love", "Bye", "See you soon"),
        ],
        9: [
            ("Subject–verb agreement", "Neither the teacher nor the students ___ present.", "were", "was", "is", "has"),
            ("Relative pronouns", "The boy ___ won the prize is my brother.", "who", "which", "whom", "whose"),
            ("Conditionals", "If it rains, we ___ indoors.", "will stay", "stayed", "would have stayed", "stay had"),
            ("Literary devices", "Repeating the same starting consonant sound ('Peter Piper picked') is", "alliteration", "assonance", "metaphor", "onomatopoeia"),
            ("Writing", "The main idea of a paragraph is usually given in the", "topic sentence", "last word", "title only", "footnote"),
        ],
        10: [
            ("Tenses", "Choose the correct sentence.", "I have lived here since 2015.", "I am living here since 2015.", "I live here since 2015.", "I lived here since 2015 till now."),
            ("Reported questions", "She asked me, 'Where do you live?' becomes", "She asked me where I lived.", "She asked me where did I live.", "She asked me where do I live.", "She asked where you live."),
            ("Figures of speech", "'I have told you a million times' is", "hyperbole", "simile", "personification", "oxymoron"),
            ("Editing", "Find the error: 'He don't like coffee.'", "don't should be doesn't", "He should be Him", "like should be likes", "No error"),
            ("Reading", "A word's meaning worked out from the sentence around it is found using", "context clues", "rhyme", "spelling", "punctuation"),
        ],
    },
    "Social Science": {
        3: [
            ("Our country", "What is the capital of India?", "New Delhi", "Mumbai", "Kolkata", "Chennai"),
            ("Directions", "The Sun rises in the", "east", "west", "north", "south"),
            ("Community helpers", "Who delivers letters?", "Postman", "Doctor", "Farmer", "Carpenter"),
            ("Festivals", "Diwali is known as the festival of", "lights", "colours", "harvest", "kites"),
            ("Transport", "Which of these travels on water?", "Ship", "Bus", "Train", "Aeroplane"),
        ],
        4: [
            ("Maps", "On a map, the top usually shows the", "north", "south", "east", "west"),
            ("India", "How many states does India have (2024)?", "28", "29", "25", "30"),
            ("National symbols", "The national animal of India is the", "tiger", "lion", "elephant", "peacock"),
            ("Water", "Which is the longest river flowing in India?", "Ganga", "Yamuna", "Narmada", "Godavari"),
            ("Landforms", "A large area of flat land is called a", "plain", "mountain", "valley", "plateau"),
        ],
        5: [
            ("Earth", "The imaginary line dividing the Earth into north and south halves is the", "Equator", "Prime Meridian", "Tropic of Cancer", "Arctic Circle"),
            ("Globe", "A model of the Earth is called a", "globe", "map", "atlas", "compass"),
            ("Continents", "Which is the largest continent?", "Asia", "Africa", "Europe", "Australia"),
            ("Forests", "People who live in and depend on forests are often called", "forest dwellers", "nomads", "traders", "city dwellers"),
            ("Government", "The head of a village panchayat is the", "sarpanch", "mayor", "governor", "collector"),
        ],
        6: [
            ("Early humans", "Early humans who moved from place to place for food were", "hunter-gatherers", "farmers", "traders", "kings"),
            ("Harappan civilisation", "The Great Bath was found at", "Mohenjo-daro", "Harappa", "Lothal", "Kalibangan"),
            ("Motions of the Earth", "Day and night are caused by the Earth's", "rotation", "revolution", "tilt only", "orbit of the Moon"),
            ("Latitude", "The Tropic of Cancer passes through India. It is a line of", "latitude", "longitude", "altitude", "contour"),
            ("Local government", "The Gram Sabha is made up of", "all adults in the village", "only elected members", "only the sarpanch", "only government officers"),
        ],
        7: [
            ("Medieval India", "The Qutb Minar was started by", "Qutbuddin Aibak", "Akbar", "Shah Jahan", "Babur"),
            ("Mughals", "Who built the Taj Mahal?", "Shah Jahan", "Akbar", "Aurangzeb", "Humayun"),
            ("Environment", "The layer of air around the Earth is the", "atmosphere", "lithosphere", "hydrosphere", "biosphere"),
            ("Interior of the Earth", "The outermost layer of the Earth is the", "crust", "mantle", "core", "magma"),
            ("Democracy", "In a democracy, the government is chosen by", "the people through elections", "the king", "the army", "the richest people"),
        ],
        8: [
            ("Modern India", "The Revolt of 1857 began at", "Meerut", "Delhi", "Lucknow", "Kanpur"),
            ("Colonial rule", "The East India Company won the Battle of Plassey in", "1757", "1857", "1764", "1947"),
            ("Constitution", "The Indian Constitution came into effect on", "26 January 1950", "15 August 1947", "26 November 1949", "2 October 1950"),
            ("Resources", "Which of these is a renewable resource?", "Solar energy", "Coal", "Petroleum", "Natural gas"),
            ("Parliament", "The two houses of the Indian Parliament are", "Lok Sabha and Rajya Sabha", "Vidhan Sabha and Lok Sabha", "Gram Sabha and Rajya Sabha", "Senate and House"),
        ],
        9: [
            ("French Revolution", "The French Revolution began in", "1789", "1857", "1917", "1776"),
            ("India: size and location", "The Standard Meridian of India is", "82°30′ E", "68°7′ E", "97°25′ E", "23°30′ N"),
            ("Democracy", "Universal adult franchise in India means voting at the age of", "18 and above", "21 and above", "16 and above", "25 and above"),
            ("Climate", "The monsoon winds that bring most rain to India blow from the", "south-west", "north-east", "north-west", "south-east"),
            ("Economics", "Land, labour, physical capital and human capital are", "factors of production", "types of taxes", "kinds of banks", "parts of a budget"),
        ],
        10: [
            ("Nationalism", "The Non-Cooperation Movement was launched by", "Mahatma Gandhi", "Jawaharlal Nehru", "Subhas Chandra Bose", "B. R. Ambedkar"),
            ("Resources", "Black soil is best suited for growing", "cotton", "tea", "rice", "coffee"),
            ("Federalism", "Power shared between the Union and the State governments is called", "federalism", "monarchy", "dictatorship", "colonialism"),
            ("Development", "The average income of a country is also called its", "per capita income", "total income", "gross tax", "national debt"),
            ("Money and credit", "The Reserve Bank of India", "supervises banks and issues currency", "gives loans to farmers directly", "collects income tax", "runs the railways"),
        ],
    },
}


def starter_questions():
    """Every starter question as a dict with a stable id; the correct option is index 0."""
    out = []
    for subject, grades in STARTER.items():
        for grade, rows in grades.items():
            for i, (topic, prompt, *options) in enumerate(rows, start=1):
                out.append(dict(question_id=f"s-{subject[:3].lower()}-{grade}-{i}", subject=subject, grade=grade,
                                topic=topic, prompt=prompt, options=list(options), answer=0))
    return out
