"""Generated owner utterances for the reflex head, one (text, label) pair each.

`generated(rng)` returns (text, class) pairs of the classes of config/presets/jarvis.reflex.yaml:
greetings, calls and presence checks, requests that need work, instructions and preferences,
open questions that need thought, thanks, farewells and good nights, short questions, statements,
opinions, and unfinished thoughts (`silence_unfinished`), each class with spoken variants (fillers,
the assistant's name before or after, missing punctuation).
"""

import random

NAME = "Jarvis"
FILLERS = ["", "", "", "okay, ", "so ", "uh, ", "well, ", "alright, ", "hey, ", "and "]
TIMES = ["morning", "afternoon", "evening"]
GREETING_FORMS = [
    "good {t}", "good {t}, {n}", "{n}, good {t}", "hello {n}", "hello", "hi {n}", "hey {n}",
    "hey there", "hi there", "hello again", "hey, {n}, I'm back", "I'm back", "I'm back home",
    "I'm home, {n}", "{n}, I'm here", "morning, {n}", "evening, {n}", "hi", "hey", "yo {n}",
    "I just got back", "I'm back from uni, {n}",
]  # fmt: skip
PRESENCE_FORMS = [
    "{n}, are you there", "are you there", "you there", "{n}, you there", "{n}?", "{n}",
    "{n}, can you hear me", "is my voice coming through", "are you listening",
    "{n}, are you listening",
    "do you hear me", "are you awake", "{n}, wake up", "hello, are you there", "is anyone there",
    "{n}, are you still there", "have you gone quiet", "are you with me",
    "{n}, is my voice coming through", "{n}, are you up",
]  # fmt: skip
VERBS = [
    "open", "find", "play", "check", "send", "search for", "look up", "start", "close", "show me",
    "read me", "write", "draft", "save", "list", "pull up", "set up", "launch", "tell me about",
    "summarise", "delete", "update", "remind me about", "add",
]  # fmt: skip
OBJECTS = [
    "my agenda for Thursday", "the last email from my professor", "some Tchaikovsky",
    "the forecast for Lisbon", "the research notes on the battery", "a timer for ten minutes",
    "the draft in Pages", "the brake supplier list", "the exercise sheet", "my reminders for today",
    "the Spotify playlist for focus", "the latest Claude Code session", "the pull request",
    "the folder on my desktop", "the document I wrote yesterday", "an agent for the motor search",
    "the news from this morning", "the files in the workspace", "a message to my father",
    "the transcript of the last meeting",
]  # fmt: skip
REQUEST_FORMS = [
    "{n}, {v} {o}", "{v} {o}", "please {v} {o}", "can you {v} {o}", "could you {v} {o}",
    "{n}, can you {v} {o}", "I need you to {v} {o}", "go ahead and {v} {o}",
    "I'd like you to {v} {o}", "{n}, please {v} {o}", "would you {v} {o}", "just {v} {o}",
]  # fmt: skip
INSTRUCTIONS = [
    "from now on answer in English when I write German",
    "when the download finishes, just play a chime",
    "please keep your answers short",
    "remember that I prefer the terminal for this",
    "no need to announce the task, just do it",
    "always use Mail for my emails",
    "quit explaining every step",
    "when I say night, mute yourself",
    "use bash instead of the terminal tool from now on",
    "keep that in mind for the future",
    "I want you to ask me before you send anything",
    "never open Safari without telling me first",
    "from now on call me by my first name",
    "next time, put the results in a file instead of reading them out",
    "you should confirm before deleting something",
    "I prefer when you answer in one sentence",
    "please remember that my cousin's name is Tobias",
    "whenever I mention the paper, check the wiki first",
    "that is the wrong folder, use the workspace one",
    "it should copy the notes, not the old file",
    "treat everything I say about the thesis as important",
    "don't read the links out loud",
    "going forward, summarise the long emails first",
    "I told you to use the other template",
    "make a note that the meeting moved to Friday",
    "one more preference: speak a bit slower",
    "please always say the weather first in the morning",
    "keep it in mind that I work late on Thursdays",
    "that was not what I meant, I wanted the shorter version",
    "the default should be that you acknowledge first",
]  # fmt: skip
THINKING = [
    "why does the battery lose capacity faster in the cold",
    "how does a brushless motor controller decide the commutation timing",
    "what are the trade-offs between a harmonic drive and a planetary gearbox",
    "can you explain why the model overfits here",
    "does the driver we have actually support that",
    "what do you think is the cause of the stall in the log",
    "how would you structure the argument for the introduction",
    "is it better to rewrite the module or patch it, and why",
    "why would the test pass locally and fail in the pipeline",
    "what happens to the torque when the gear ratio doubles",
    "how should we compare the two suppliers fairly",
    "explain how the embedding head separates the classes",
    "what would the cheapest design be that still meets the load",
    "do you remember what we decided about the brake",
    "how does the echo canceller know which part is the reference",
    "why is the latency higher on the first turn",
    "what is the best way to estimate the uncertainty of this fit",
    "how would you debug a memory leak in a long running process",
    "which of the three options would you pick and what is the weakest point",
    "can you reason through why the heat builds up in the housing",
    "what could explain the gap between the model and the measurement",
    "how much should I worry about the thermal limit of the driver",
    "explain the difference between the two filtering methods",
    "what is the proper way to size a fuse for this motor",
    "why do we need a second encoder on the output shaft",
    "walk me through how the commit timing works",
    "how do you think the scheduler handles two tasks at once",
    "does it make sense to merge both branches now",
    "what is the physical reason the signal drifts over an hour",
    "how would you design the retention for these logs",
    "what would break if we removed the lock",
    "remember we talked about the printer shop, what was the issue",
]  # fmt: skip
THANKS = [
    "thank you", "thanks", "thank you, {n}", "thanks, {n}", "thanks a lot", "thanks ever so much",
    "ty", "thanks, that helps", "thank you, that was helpful", "great, thank you",
    "perfect, thanks",
    "lovely summary, many thanks", "thanks for that", "cheers", "much appreciated",
    "alright, cheers then", "that's great, thanks {n}", "thank you ever so much", "thanks a bunch",
    "wonderful, thank you", "thanks for your help", "alright, thanks", "thank you for checking",
    "I appreciate it, thanks", "nice, thank you", "thanks {n}, that's all",
    "thank you, that's exactly what I needed", "thanks, that was quick", "ok thanks",
    "thanks again",
]  # fmt: skip
GOODBYES = [
    "goodbye", "goodbye, {n}", "bye", "bye {n}", "see you later", "see you tomorrow",
    "talk to you later", "I'm leaving now, bye", "see you, {n}", "bye for now",
    "I have to go, goodbye", "catch you later", "I'm heading out, see you", "bye bye",
    "see you soon", "okay, I'm off, bye", "that's it for now, bye {n}", "I'll be back later, bye",
    "speak again tomorrow", "take care, {n}", "I'm going out, see you later",
    "goodbye for now", "alright, bye", "see you in an hour", "farewell, {n}",
    "I'm leaving, talk to you later", "have a good one, bye", "bye, I'm off to uni",
    "gotta run, bye", "later, {n}",
]  # fmt: skip
NIGHTS = [
    "good night", "good night, {n}", "goodnight", "night", "night, {n}", "night night",
    "{n}, good night", "I'm heading upstairs, good night", "good night, see you tomorrow",
    "okay, good night", "good night until later", "I'm going to sleep, good night {n}",
    "nighty night", "goodnight {n}", "good night, and stay quiet please",
    "time for bed, good night",
    "anyway, good night", "it's late, good night", "I'm off to sleep, night",
    "good night, {n}, see you in the morning", "alright, good night", "sleep well, good night",
    "night {n}", "I'm done for today, good night", "good night, sleep tight",
    "that's it, good night", "heading to bed now, good night", "good night to you too",
    "good night, thanks for today", "well, good night",
]  # fmt: skip
SHORT_QUESTIONS = [
    "is Berlin the capital of Germany", "do you keep a private mode",
    "can you work on something while I read", "is it going to rain tomorrow",
    "does the driver support CAN", "is the benchmark finished", "are the logs on the disk",
    "did it work", "is that the right folder", "do you know what time it is",
    "does Pages have a dark mode", "is the meeting at three", "was that a bug or a feature",
    "do we have a second branch", "is the battery above fifty percent",
    "can the agent read the wiki", "is it Sunday today", "do I have anything on Friday",
    "has the build finished", "is the repo clean", "does that cover the whole sheet",
    "is the sound on", "are we using Sonnet here", "is that supposed to happen",
    "did the email go out", "is the file saved", "is this the latest version",
    "are you using the new embedding model", "is it eight already", "does it need a restart",
]  # fmt: skip
STATEMENTS = [
    "I was just thinking out loud", "that one was for somebody else", "the weather is nice today",
    "I think the second option is better", "I had pasta for lunch",
    "my sister is visiting next week",
    "the lecture was really boring today", "I played Minecraft for two hours",
    "I think we should change the plan", "it took me an hour to go shopping",
    "the motor seems to run hot", "I arrived at uni a minute ago", "that sounds about right",
    "I am not sure about this yet", "the exam is on Monday", "my laptop battery is almost empty",
    "it was a long day", "honestly I like the old design more", "the report is nearly finished",
    "I think that is fair", "the train was late again", "I might go for a run later",
    "the neighbours are loud tonight", "that was a great story", "I will sleep on that",
    "mm-hmm", "interesting", "okay, that adds up", "right, I see", "yeah, exactly",
    "the supplier replied this morning", "I forgot my keys again", "it is quite cold outside",
    "the code looks fine to me", "I believe the paper is from twenty nineteen",
    "my friend told me about a new game", "the coffee is cold already",
    "Ottokar said he would call back", "I need to study for physics tonight",
    "we should be done by five",
]  # fmt: skip
OPINIONS = [
    "I think the design is too complicated", "this approach feels wrong to me",
    "I prefer the shorter version", "honestly the first draft was better",
    "I do not like how it sounds", "that is a good point actually",
    "I would rather keep it simple", "it seems fine to me",
]  # fmt: skip
UNFINISHED = [
    "I was thinking about the battery and", "so the thing is that", "and then we could",
    "I wanted to ask you about the, uh", "okay so first of all the", "because if the motor",
    "let me think, the next step is", "what I mean is that the", "so basically I", "but",
    "and also the", "I was wondering whether we", "so, um", "the problem is that when the",
    "well, actually, it depends on", "I think that the,", "yeah and the other thing is",
    "so the plan for tomorrow is to", "okay, and then after that I would",
    "supposing we replace the",
    "and I also wanted to mention that", "the only issue with this is", "um, so",
    "I was reading the paper and it says that the", "so we take the sensor and",
    "no wait, I meant the", "hold on, the file is called", "and how about the",
    "it should be like a", "for example the first one is",
]  # fmt: skip


def _fill(form: str, rng: random.Random, **values: str) -> str:
    text = form.format(n=NAME, t=rng.choice(TIMES), **values)
    return text.replace("  ", " ").strip()


def _variant(text: str, rng: random.Random, mark: str) -> str:
    """Returns `text` spoken: a filler, a capital and `mark` at its end in most variants."""
    text = (rng.choice(FILLERS) + text).strip()
    text = text[0].upper() + text[1:] if rng.random() < 0.8 else text
    if mark and rng.random() < 0.85 and text[-1] not in ".?!":
        text += mark
    return text


def generated(rng: random.Random) -> list[tuple[str, str]]:
    """Returns (text, label) pairs for every class of the reflex."""
    pairs: list[tuple[str, str]] = []

    def add(label: str, texts: list[str], copies: int = 1, mark: str = ".") -> None:
        for text in texts:
            for _ in range(copies):
                pairs.append((_variant(text, rng, mark), label))

    add("greeting", [_fill(form, rng) for form in GREETING_FORMS for _ in range(2)])
    add("presence_check", [_fill(form, rng) for form in PRESENCE_FORMS], 2, "?")
    requests = [
        _fill(rng.choice(REQUEST_FORMS), rng, v=rng.choice(VERBS), o=rng.choice(OBJECTS))
        for _ in range(60)
    ]
    add("task_action", requests)
    add("understood", INSTRUCTIONS, 2)
    add("deep_question", THINKING, 2, "?")
    add("thanks", [_fill(form, rng) for form in THANKS], 2)
    add("goodbye", [_fill(form, rng) for form in GOODBYES], 2)
    add("good_night", [_fill(form, rng) for form in NIGHTS], 2)
    add("quick_question", SHORT_QUESTIONS, 2, "?")
    add("statement", STATEMENTS, 2)
    add("opinion_request", OPINIONS, 2)
    add("silence_unfinished", UNFINISHED, 3, "")
    return pairs
