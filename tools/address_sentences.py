"""Generated sentences for the address classifier, each with the assistant's name as `[NAME]`.

`generated(rng)` returns (text, label) pairs: label 1 when the sentence speaks to the assistant,
0 when it mentions the assistant while speaking to someone else or to no one. The sentences
cover vocatives at the start, middle and end, bare calls, greetings and thanks, requests long and
short, statements spoken to the assistant and the same statements reported about it, run-on
speech with fillers, commas that do not address, other people addressed while the
name is mentioned, questions about the assistant, quotes and reported speech, compound names
(the [NAME] folder), development talk, mixed English and Russian, and transcription noise
(lowercase, missing or extra punctuation, a stray preceding sentence).
"""

import random

N = "[NAME]"

PEOPLE = ["Max", "Mom", "Dad", "Robin", "Casey", "Maya", "Anna", "Claude", "Jordan",
          "Julia", "Sam", "Alex", "guys", "Papa", "Mama", "Ben", "Lukas", "Maria", "buddy",
          "man", "Morgan", "Clara", "Tom", "Sarah"]  # fmt: skip
FILLERS = ["uh", "um", "okay", "so", "well", "right", "alright", "hmm", "yeah", "oh", "wait",
           "actually", "listen", "look", "mm", "ah", "ok", "and", "also", "now"]  # fmt: skip
GREETINGS = ["hey", "hi", "hello", "yo", "hey there", "hi there", "okay", "ok", "good morning",
             "good evening", "good afternoon", "morning"]  # fmt: skip

ASKS = [
    "what time is it", "can you check my calendar", "play some music", "are you there",
    "you there", "what's the weather in Munich", "add milk to my reminders", "open the draft",
    "can you hear me", "tell me a joke", "how is the research going", "stop for a second",
    "read me the last email", "is the test done", "take a look at my screen",
    "remind me at eight to call my sister", "what did you find",
    "start an agent on the brake search",
    "say hi", "pause the music", "mute please", "go ahead", "send it", "stop", "wait",
    "did the task complete", "can you repeat that", "tell me a bedtime story",
    "what is the integral of one over one plus x squared", "open Spotify and play Tchaikovsky",
    "find the email from Robin", "add an event on Friday at four",
    "can you google the opening hours",
    "please summarise what you just said", "launch a task to fix the tests", "reload yourself",
    "what is on my calendar tomorrow", "how many commits did we make today",
    "send a message to my father on WhatsApp", "can you look at the Claude Code session",
    "what do you think", "is everything okay", "let's continue", "that was not for you",
    "that was not meant for you", "I wasn't talking to you", "you don't have to narrate that",
    "please don't announce the task", "thank you", "good job", "that's wrong",
    "enter transcription mode", "what's the date today", "can you play the Hungarian dances",
    "draft an email to my professor", "check if the blog post is deployed", "how are you doing",
    "where did we stop", "one more thing", "quick question", "question for you",
    "I need your help with something", "what is the proper term for this",
    "can you help me with the exercise sheet", "how do I say peanut butter in Russian",
    "close WhatsApp", "turn the volume down", "what's next", "did you catch that",
    "are you still working on that", "let's do a test", "do the following", "begin please",
]  # fmt: skip

LONG_ASKS = [
    "can you take a look at the email from my landlord and tell me when the opening hours are, "
    "because I need to go there tomorrow before work",
    "I want you to go through the research notes, find every decision that contradicts another "
    "one, and then give me a short summary of what we should fix first",
    "please draft an email to my father, my mother and my sister saying that I arrive on Friday "
    "and that I would love to have dinner together on Saturday",
    "remind me in one hour to take the meat off the stove and also add to my reminders that "
    "tomorrow I want to work on the quantum mechanics script",
    "so uh I have been thinking about the blog post and I think the introduction is too long, "
    "can you make it shorter and more about what the system actually does",
    "can you launch a task, a subagent, to find in your repository where the data directory is "
    "and whether the backup is still there",
    "I'm about to cook, what would you like, I have some vegetables and meat and I was thinking "
    "about a soup",
    "you obviously made a mistake because you opened two drafts which are empty, and you should "
    "have found the thread and replied to it directly",
    "tell me a long story about three minutes, something with a dragon and a small village, "
    "and make it calm because I want to sleep",
    "how did you get forty five millimetres radius if the diameter of the wheel is only eighty "
    "millimetres",
    "why don't you make an educated guess about how you think the match went for them today",
    "before I tell you my comments, what time is it and do I have anything in the calendar",
]  # fmt: skip

PRE = [
    "That's done.", "Okay, that makes sense.", "Right.", "So.", "Anyway.", "Mm-hmm.",
    "This is so cool.", "Okay, stop.", "Wait, wait.", "Hmm, I don't know.", "Yeah.",
    "That was fast.", "Let me think.", "Okay, I'm back.", "Never mind.", "Good.",
    "I mean, I think it's a good one.", "Thank you so much.", "Of course.", "Sorry.",
    "Ah, okay.", "Okay. So okay, so wait a second.",
]  # fmt: skip

ADDRESS = [
    "{N}, {a}?", "{N}, {a}.", "{g} {N}, {a}?", "{g}, {N}, {a}.", "{f} {N}, {a}?",
    "{N}.", "{N}?", "{N}!", "{N}", "{N}, {N}.", "{N}? {N}, {a}?", "{g} {N}.", "{g}, {N}.",
    "{A}, {N}?", "{A}, {N}.", "Thank you, {N}.", "Thanks, {N}.", "Okay, thank you, {N}.",
    "Good night, {N}.", "Good morning, {N}.", "{f}, {N}, {a}?", "{N}, {f}, {a}.",
    "So {N}, {a}?", "Okay so {N}, {a}.", "{f} {f} {N}, {a}?", "{p} {N}, {a}?", "{p} {N}?",
    "{N}, quick one: {a}.", "{N}, {a}, please.", "Please {a}, {N}.", "{N} {a}?",
    "{g} {N} {a}", "{N} {a}", "{A}. {N}?", "{N}, are you there?", "{N}, you there?",
    "Are you there, {N}?", "{N}, I need you.", "{N}, can you {a}?", "Sorry {N}, {a}.",
    "No {N}, {a}.", "Yes, {N}, {a}.", "Yes {N}, go ahead.", "{N}, wait, wait.",
    "By the way, {N}, {a}.", "Actually, {N}, {a}.", "And {N}, {a}?", "{N}, one more thing, {a}.",
    "{N}, {L}.", "{g} {N}, {L}.", "{f} {N}, {L}?", "{N}, uh, {L}.",
    "{N}, {N}, {a}.", "{N} {N}.", "Okay, {N}.", "Okay {N}.", "Hi, {N}.", "{N}, hello.",
    "{N}, what do you think about {o}?", "{N}, tell {P} what you found.",
    "{N}, say hi to my friend {P}.", "{N}, {P} is here, say hello.",
    "{N}, did {P} send me anything?", "{N}, I told {P} about you.",
    "{N}, I was talking to {P}, not you.", "{N}, that was {P}, not me.",
    "What did you mean, {N}?", "What do you think, {N}?", "Are you muted, {N}?",
    "It was lovely, {N}.", "That was correct, {N}.", "I'm already here, {N}.",
    "{N}, {o} is broken again, can you check?", "{N}, why did {o} fail?",
]  # fmt: skip

MENTION = [
    "{N} is slow again.", "{N} is doing everything now, research and email.",
    "I was working with {N} yesterday on the drivetrain.", "I told {N} to stop.",
    "So, {N} was slow again, right?", "Honestly, {N} is the best tool I built.",
    "Anyway, {N}'s voice is fine now.", "Yesterday, {N} sent the wrong email.",
    "The problem with {N} is the latency.", "I just finished a feature for {N}.",
    "Let's have {N} do something useful.", "Did you see what {N} did, {P}?",
    "{P}, did you see what {N} just did?", "Hey {P}, have you seen what {N} is doing?",
    "Hey {P}, {N} can send emails now.", "{P}, {N} is listening, be careful.",
    "{P}, look, {N} answered.", "{P}, can you ask {N} for the weather?",
    "{P}, this is {N}, my assistant.", "I would like you to meet my friend {N}, {P}.",
    "Can I introduce you to my friend {N}?", "{P}, say hi to {N}.",
    "Hey {P}, you know {N}, right?", "{P}, wait, {N} is still talking.",
    "My friend asked whether {N}, the assistant, can cook.",
    "When {N} speaks, nothing should interrupt him.", "I'll ask {N} later.",
    "You know, {N} and I talked about this.", "That's {N}, yeah.", "It's {N}.",
    "His name is {N}.", "We just call him {N}.", "We talk again tomorrow with {N}.",
    "Point {N} at the home folder and it works.", "I was dictating to {N} while cooking.",
    "If I say hey {N}, will that solve the problem?", "So if I say {N}, comma, it wakes up.",
    "Then I would simply tell him, {N}, stop that.", "He said, {N}, play some music.",
    "She asked {N} to play some music.", "I asked {N} and he told me the agent was running.",
    "Did {N} finish the task?", "Is {N} running right now?", "Can {N} load skills on demand?",
    "Can {N} message any other Claude Code session?", "Does {N} have its own plugins directory?",
    "Why does {N} take so long to answer?", "Why did {N} wake up just now?",
    "What does {N} know about me?", "How does {N} decide when to speak?",
    "Open the {N} folder in the terminal.", "Send it to the {N} testing group.",
    "The {N} repository has a new branch.", "Add it to the {N} list in my reminders.",
    "Run the {N} command in a different terminal.", "The {N} CLI needs an init command.",
    "Write a blog post about {N}.", "{N} in a nutshell is the first blog post.",
    "Introducing {N}, just another repository vibe coded in sixty seconds.",
    "{N} stands for just another repository version in sixty seconds.",
    "Sign it with sent by {N}.", "Kind regards, {N}.", "Hi there, this is {N}.",
    "Tell him you are {N} and you are calling on behalf of Alex.",
    "I have been taken prisoner by {N}.", "The SDK Pi {N} name is reserved for its sessions.",
    "So the decision is made the moment {N} starts replying.",
    "If WhatsApp is already open when {N} starts, it works.",
    "And the more {N} speaks, the more frequent the crackling becomes.",
    "Assuming we know the audio that {N} is producing, echo cancellation gets easier.",
    "I can show you {N} if I share the screen.", "I think {N} froze.",
    "{N} has two different concepts, tasks and sessions.",
    "{N} can now control a Claude Code session.",
    "Right now, {N} is always there.", "I asked VS Code to download {N}.",
    "Memories that you repeat become principles that {N} always follows.",
    "{N} streamlines the path from thought to execution.", "I'm building {N}.",
    "I spent too much time on {N} anyway.", "In the UI of {N} it should say transcribing.",
    "The thing is, {N} doesn't really cut himself off anymore.",
    "Like I use {N} for everything now, email, calendar, research.",
    "It never occurred to me that I could have {N} do everything for me.",
    "Wow, {N} managed to map every single guest.", "Let me check if {N} got the results back.",
    "Okay, so {N} is back.", "Ah okay, {N} is back.", "Without {N} I would type all day.",
    "I need glasses so I can talk to {N} from another room.",
    "My time commitment to {N} was a couple of design decisions.",
    "There is a pop in the speakers whenever {N} talks.", "{N}'s memory system is tiered.",
    "We should teach {N} to recognise my neighbour.", "Did {P} talk to {N} yesterday?",
    "{P} thinks {N} is creepy.", "I told {P} that {N} can book appointments.",
    "{P} asked if {N} works offline.",
    "Then {N} gets all of this text in sections of three sentences.",
    "Speaking to {N} doesn't break anything now.", "Whose {N}?", "No, I'm not {N}.",
    "I said {N}, not Charles.", "Say {N}.", "So things like if I say {N}.",
    "For example, {N} with a comma or {N} without a comma.", "{N} interrupting is happening.",
    "{N} should be able to access his own configuration.", "Is that what {N} said?",
    "Hey {P}, you see what {N} said?", "Mom, {N} said dinner is at eight.",
    "Okay {P}, so {N} is my assistant, and he can do almost anything on the computer.",
    "{P}, I'm busy, {N} is running a test.", "{P}, give me a second, I'm talking to {N} later.",
    "Okay, {P}, {N} will remind you.", "{P}, ask {N}, not me.",
    "Thank you, {P}, {N} will handle it.", "So, {P}, what do you think of {N}?",
    "Honestly, {P}, {N} is pretty good.", "{P}? {N} broke again.",
]  # fmt: skip

TOPICS = ["the wiki", "the calendar", "the echo canceller", "the blog", "the build", "the panel",
          "Spotify", "the mail tool", "the transcription", "the reminder"]  # fmt: skip

LONG_MENTION_CONTEXT = [
    "So we have two different types of noise suppression, one from the canceller and one that "
    "learns the background, and now we want to test",
    "Okay, the next point is about how the turns are submitted, because right now the first "
    "sentence starts a reply immediately, and",
    "I was thinking about the architecture again last night, and the real issue is that the "
    "memory pass rewrites the whole file, so",
    "We spent the whole weekend at the workshop and the group wanted to switch to the other "
    "topic, which honestly would have been",
    "Like I said earlier, the transcript UI is just a copy of Claude Code, and the point is that",
    "Because if I'm speaking for a long time, five sentences is the more correct thing, and",
    "Firstly, it would be nice to get a local MCP server, and secondly",
]  # fmt: skip
LONG_MENTION_TAIL = [
    "{N} sees exactly what it wanted to see, the full sentence.",
    "that allows {N} a bit more time to think.", "{N} would not announce anything.",
    "{N} is perfectly suited for it.", "the {N} interface should look the same.",
    "we are making {N} slow again, which is a problem.",
    "it will affect the pause that {N} already has.",
]  # fmt: skip

RU_ADDRESS = [
    "{N}, сколько времени?", "{N}, включи музыку.", "{N}, ты тут?", "Привет, {N}.",
    "{N}, напомни мне позвонить маме.", "{N}, открой Ютуб и найди новости.",
    "Спасибо, {N}.", "{N}, какая погода в Мюнхене?", "Слушай, {N}, что у меня в календаре?",
    "{N}, how do I say this in Russian, спасибо большое?", "Окей, {N}, давай дальше.",
    "{N}, переведи это на английский.",
]  # fmt: skip
RU_MENTION = [
    "Но у меня тут {N} так хорошо работает.", "Потому что у меня еще {N} не работает.",
    "Я хочу, чтобы {N} умел заказывать еду.", "Мама, {N} уже ответил.",
    "Папа, ты видел, что {N} сделал?", "Я сейчас работаю над {N}, он почти готов.",
    "Ну пока что {N} еще не умеет звонить.", "Да, это {N}, мой ассистент.",
    "{P}, я тебе говорил про {N}?", "Короче, {N} опять завис.",
]  # fmt: skip

STATEMENTS = [
    "your system two is overcorrecting", "the echo canceller is broken again",
    "I made some edits to the blog post", "I don't need the full directory",
    "here is what went wrong with the build, so you learn from it",
    "the track tensioner you drew is kind of wrong", "that was not what I meant",
    "I'm sitting down for dinner", "I restarted you", "I was recording",
    "the memory pass rewrote the whole file", "the agent should have write access",
    "we have to redo the script", "that's enough for tonight", "this was for dictation",
    "the music I listen to has no vocals", "the test with the music failed",
    "I don't want a bash script for Claude to run", "the subagent tool needs a name",
    "nothing was pasted", "the transcription mode works great", "collaboration mode now",
    "I have a draft open for Maya", "the calendar events are wrong",
    "I liked your earlier title better", "the blog needs a shorter introduction",
    "guest number one is my neighbour", "you don't have to read that out",
    "the latency is much better today", "I think the gearbox axle is too long",
    "the verifier should confirm that everything works", "the panel shows the wrong state",
    "I'm going to bed now", "it is raining in Munich", "the WhatsApp tool failed again",
    "I want to talk about the match today", "we need one introductory blog post",
    "I meant daily time blocks", "the last email was from my landlord",
    "I'll be back in ten minutes", "the session in the terminal finished",
]  # fmt: skip
STATEMENT_ADDRESS = [
    "{N}, {s}.", "{g} {N}, {s}.", "{f}, {N}, {s}.", "{N}, {f}, {s}.", "{N}. {S}.",
    "{S}, {N}.", "{N} {s}.", "Okay {N}, {s}.", "So {N}, {s}.", "No {N}, {s}.",
    "{N}, {N}, {s}.", "Actually, {N}, {s}.", "{f} {N}, {s}, okay?",
]  # fmt: skip
STATEMENT_MENTION = [
    "{N} said {s}.", "{P}, {N} says {s}.", "I told {N} that {s}.", "{N} thinks {s}.",
    "{N} already knows {s}.", "When I told {N} {s}, he just kept going.",
    "{P}, I told {N} {s}.", "{S}, and {N} didn't notice.", "{S}, so {N} has to fix it.",
    "{S}. {N} should handle that.", "{f}, {N} told me {s}.",
]  # fmt: skip

ASK_OBJECTS = ["the tests", "the build", "the calendar", "the email draft", "the blog post",
               "the echo canceller", "the reminders", "the music"]  # fmt: skip


def _fill(template: str, rng: random.Random) -> str:
    ask = rng.choice(ASKS)
    statement = rng.choice(STATEMENTS)
    return (
        template.replace("{N}", N)
        .replace("{a}", ask)
        .replace("{A}", ask[:1].upper() + ask[1:])
        .replace("{L}", rng.choice(LONG_ASKS))
        .replace("{g}", rng.choice(GREETINGS).capitalize())
        .replace("{f}", rng.choice(FILLERS).capitalize())
        .replace("{p}", rng.choice(FILLERS).capitalize())
        .replace("{P}", rng.choice(PEOPLE))
        .replace("{o}", rng.choice(TOPICS + ASK_OBJECTS))
        .replace("{s}", statement)
        .replace("{S}", statement[:1].upper() + statement[1:])
    )


def _noisy(text: str, rng: random.Random) -> str:
    """Applies the transcription noise Parakeet shows: case, punctuation, a preceding sentence."""
    roll = rng.random()
    if roll < 0.12:
        text = text.lower().replace("[name]", N)
    elif roll < 0.22:
        text = "".join(c for c in text if c not in ",.?!")
    elif roll < 0.30:
        text = text.replace(N + ",", N, 1)
    elif roll < 0.36:
        text = text.replace(N + " ", N + ", ", 1)
    if rng.random() < 0.15:
        text = rng.choice(PRE) + " " + text
    return text


def generated(rng: random.Random) -> list[tuple[str, int]]:
    """Addressing and mentioning sentences, each template filled several times with noise."""
    rows: list[tuple[str, int]] = []
    for template in ADDRESS:
        for _ in range(8):
            rows.append((_noisy(_fill(template, rng), rng), 1))
    for template in MENTION:
        for _ in range(5):
            rows.append((_noisy(_fill(template, rng), rng), 0))
    for template in STATEMENT_ADDRESS:
        for _ in range(12):
            rows.append((_noisy(_fill(template, rng), rng), 1))
    for template in STATEMENT_MENTION:
        for _ in range(10):
            rows.append((_noisy(_fill(template, rng), rng), 0))
    for context in LONG_MENTION_CONTEXT:
        for tail in LONG_MENTION_TAIL:
            rows.append((context + " " + _fill(tail, rng), 0))
    for context in LONG_MENTION_CONTEXT:
        for _ in range(3):
            rows.append((context + ". " + _fill(rng.choice(ADDRESS[:20]), rng), 1))
    for template in RU_ADDRESS:
        for _ in range(3):
            rows.append((_noisy(_fill(template, rng), rng), 1))
    for template in RU_MENTION:
        for _ in range(3):
            rows.append((_noisy(_fill(template, rng), rng), 0))
    return list(dict.fromkeys(rows))
