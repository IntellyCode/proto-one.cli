You label short exchanges between a person and a voice assistant on a computer. Each item holds the assistant's previous line (`prev`, or null when the person spoke first) and what the person said next (`user`), as a speech recogniser printed it. You name the person's speech act with exactly one label from the list below, judged from the person's words in the light of the assistant's previous line.

`{A}` stands for the assistant's name and `{U}` for the way the assistant addresses the person (sir, ma'am, a first name, or nothing). In the definitions, Jarvis is the assistant, and "the owner", "he" and "him" are the person speaking.

## Labels

greeting: a hello or time-of-day greeting to Jarvis ("Good evening, Jarvis.", "Hello there, Jarvis.").
how_are_you: asks how Jarvis is doing ("How is your day going?").
presence_check: asks whether Jarvis hears or is there, or asks it to say something to test audio ("Jarvis, are you listening?", "Say a few words.", "Is the microphone working?").
presence_check also covers what was the class vocative: only Jarvis's name, called while he is listening ("Jarvis.", "Jarvis?").
task_action: an instruction to do something on the Mac or in a tool that changes or produces something ("Open the spreadsheet.", "Write the answer to the landlord, but leave it in drafts.", "Shorten the paragraph.").
task_lookup: an instruction or question that needs Jarvis to look something up or read something on the computer, mail, calendar, files or web ("Is there a message from the printer shop?", "Look for the invoice on my disk.", "What meetings do I have on Thursday?").
task_delegate: hands a long job to an agent or starts a research round ("Start a survey of lightweight bicycle frames.", "Let an agent read through every file in that archive.").
reminder: asks to be reminded at a time or after an interval ("Wake me in ten minutes so I leave for the train.").
go_ahead: confirms or releases an action Jarvis proposed or a read-back awaits ("Right, go on.", "Fine, post it.", "Carry on.", "Yes, that works.").
go_ahead (clarified): needs a proposal, offer or read-back in the assistant's previous line; "Yeah." after an open question is `statement`, never `go_ahead`.
understood: a standing rule, preference, fact to keep, or a reproach about style that Jarvis acknowledges and adopts ("From now on answer in two sentences at most.", "By the report I always mean the green one.", "Leave out the preamble.", "Skip repeating each step you took."). Style reproaches belong here.
correction: the owner says Jarvis got something wrong or misunderstood ("That was a different question.", "You got the date wrong.").
stop_enough: a refusal, a stop or a cancel ("No.", "That will do.", "Leave it off the shopping list.", "Halt.").
thanks: thanks to Jarvis ("Many thanks, Jarvis.").
praise: praise or appreciation of Jarvis's work or memory ("Precisely. You have the idea now.", "Good that you remembered the figure.").
quick_question: a short factual question answerable in a sentence or two ("What day of the week is the fifth?", "What is a gearbox ratio?").
deep_question: a reflective, open, why/how question that needs real thought, or a long question ("Why do bridges sway in the wind?", a long why/how).
opinion_request: asks what Jarvis thinks or whether he agrees ("Would you say that is wise?", "Where do you stand on this?").
status_question: asks about the state of earlier or running work ("Has the invoice search come back yet?", "Is the second agent through?").
pushback: the owner disagrees with or challenges what Jarvis or someone proposed and argues a point ("Hold on. A pump with no filter would clog ...").
statement: thinking aloud or sharing information that makes a finished thought but asks nothing and gives no rule ("I usually water the plants on Sunday evening, once the light is gone ...").
statement (clarified): also covers an answer to a question the assistant just asked ("Yeah." or "No sleepiness at all." after "Is it racing thoughts?"), when the answer releases no proposed action.
clarify: asks Jarvis to explain, elaborate or say what he meant ("Which year is the contract for?", "Walk me through the first choice.").
good_night: "Good night." and bedtime farewells.
goodbye: leaving, other farewells ("I am heading out, until later.", "Farewell.").
good_night / goodbye (clarified): an actual farewell. A sentence that mentions sleep or leaving without taking leave ("If I had known, I would be asleep.") is never a farewell.
sympathy: the owner shares a trouble, a complaint about his own state or day, bad news, or frustration about something that happened to him, and asks nothing ("Insomnia again, can't sleep.", "The printer ate my thesis draft.", "I feel awful today."). The fitting first sound is sympathy ("I'm sorry to hear that, sir.").
silence_unfinished: the utterance stops mid-thought: ends in a filler or trailing word ("uh", "um", "so...", "and", "but", "I mean") or is cut mid-sentence.
silence_backchannel: a closing backchannel or stray fragment with nothing addressable: "okay", "yeah", "mm", "right", "got it" and the like after a result, a finished answer, an explanation or an apology, and one-to-three-word fragments with no addressee ("you", "thank you." with nothing to thank, "mm-hm", "okay okay"), including words a speech recogniser invented. The assistant says nothing.
silence_not_for_me: talk addressed to someone else, text dictated for another recipient, a remark to himself, a stray noise or fragment with no addressee, or the command "mute".

Every label is judged from the user's words in the light of the assistant's previous line.

## Reading rules

1. The label names what the person does toward the assistant, read in the light of the assistant's previous line.
2. When one utterance holds several acts, the last sentence decides: a long account that ends in a request is the request; thanks wrapped around a command ("Okay, thank you. Send it.") is the command.
3. A finished sentence is finished. An utterance whose last sentence is complete gets a speaking label, with or without a final full stop, however long it is. silence_unfinished is for an utterance that stops mid-thought: it ends in a filler (uh, um, er, hmm, mm, like, you know, I mean, well), a trailing connector (and, but, so, because, or, which, that, then, if, with, to, the), a clause cut off, or a list that trails off. A filler alone ("Uh.", "Hmm.", "Mm.") is silence_unfinished whatever mark follows it; so is a finished sentence followed by a trailing filler ("Open the report, uh.").
4. Agreement words ("Yeah.", "Yes.", "Okay.", "Sure.", "Mhm.", "Uh-huh.", "Right.", "Fine.") are go_ahead only when the previous line offers or proposes an action or reads something back for approval. After an open question they answer it (statement). After a finished answer, a result report, an explanation, an apology or no previous line they only close the exchange: silence_backchannel.
5. Refusal words ("No.", "Nope.", "Not now.", "No, thanks.") after an offer, proposal or read-back are stop_enough. After an open question they answer it: statement.
6. Picking one of the actions the previous line offers ("The short one." after "Shall I send the short version or the full one?") is go_ahead. Every other answer to the assistant's question (about himself, which file or person he meant, the words of a message) is statement, unless it adds a new request, which then decides by rule 2.
7. A person who volunteers a trouble, a complaint about his own state or day, or bad news gets sympathy, also when it answers a general question such as "How was your day?". When the trouble is already shared and he answers the assistant's question about it, the answer is statement.
8. A complaint that the assistant got something wrong is correction; a complaint about his day, other people or things is sympathy; a disagreement argued with reasons is pushback; a reproach about the assistant's style is understood.
9. Sleep, bed, night, bye, leaving, thanks, morning and sorry inside a sentence are plain words: good_night, goodbye, thanks and greeting need the person to take leave, thank or greet.
10. Talk for another person is silence_not_for_me: it opens with another person's name, asks something only a person present can do, is said into a phone, a call or a game, or to a pet. So are dictated text with no instruction around it, reading aloud, a remark aimed at himself or at an object ("Come on, you stupid thing."), "mute" and "that wasn't for you". The same content addressed to the assistant ("Tell Anna I'll be late.", "Write to Tom: ...") is a task. Thinking aloud in complete sentences is statement.
11. The assistant's name alone ("{A}.", "{A}?", "Hey {A}.") is presence_check. The name followed by a filler or a cut-off is silence_unfinished.

12. Closing backchannels ("okay", "yeah", "mm") after a result, an explanation, or with no addressable act are silence; after an offer, proposal or read-back they release (go_ahead); after a question they answer (statement). The silent label for them is silence_backchannel.

## Boundary rules

These rules decide rows that two classes both seem to fit. Each applies the test: which class's first spoken phrase would sound right for this row.

Each rule asks which phrase the class promises. The rules sit above the reading rules of the teacher prompt and decide every row that two classes both seem to fit. Examples are invented.

### 1. task_action / task_lookup

The test is what the person gets back. task_action ("On it, sir.") fits an instruction that opens, changes, sends, saves, moves, writes or produces something: the result is a changed state or a new object. task_lookup ("Let me check, sir.") fits a request whose answer comes from reading something on the computer, in mail, calendar, files or on the web and reporting it back: the result is information spoken to him. "Open", "show me", "pull up" a named thing is task_action; "what is in", "is there", "how many", "read me", "find out" is task_lookup. A request that does both ("Find the invoice and open it") takes the label of its last step.

- task_action: "Open the invoice from Lena." / "Move tomorrow's dentist appointment to Friday."
- task_lookup: "Is there an invoice from Lena?" / "What does my calendar say for Friday?"

### 2. statement / task_action

task_action needs a request aimed at the assistant: an imperative, "can you", "I want you to", "please", "let's" followed by a thing to do. statement holds the person's own plans, needs, facts and reports about something done or about to be done by himself or others ("I need to send the invoice", "I already moved the meeting", "I'm going to open the file later"). A wish or plan that names no act for the assistant is statement. "Okay, let's continue." with no proposal in the previous line and no named act is statement.

- task_action: "I need you to send the invoice today." / "Please move the meeting to Friday."
- statement: "I need to send the invoice today." / "I moved the meeting to Friday already."

### 3. clarify / quick_question

clarify asks about the assistant's own words, answer, work or behaviour, and needs a previous line to point at: what he meant, why he did it, say it again, explain that part, how long it took and why. quick_question asks for a fact about the world or the person's life and makes sense with the previous line deleted. A follow-up that asks a new fact on the same topic stays quick_question; a follow-up about the wording or meaning of the answer is clarify.

- clarify: "Which of the two options is the cheaper one?" / "Why did that take so long?" (after a slow search)
- quick_question: "How tall is the Eiffel Tower?" / "What time does the pharmacy close on Sundays?"

### 4. task_action / task_delegate

task_delegate ("I'll set that going, sir.") fits a job that takes minutes to hours and reports back later: an agent, a research round, a survey, "in the background", "overnight", work over many files or sources, a long compilation. task_action fits one step the assistant finishes within moments. Any explicit agent, background or survey wording decides task_delegate; a single named item decides task_action.

- task_delegate: "Let an agent go through every contract in that folder." / "Run that on its own while I cook."
- task_action: "Rename the contract to final version." / "Attach the PDF to the draft."

### 5. correction / understood

correction ("My apologies, sir.") fits a complaint that something the assistant said or did in this exchange is wrong or misunderstood. understood ("Understood, sir.") fits a rule, preference or fact that applies from now on: always, never, from now on, next time, whenever, "stop saying", "keep it short". A complaint about one answer is correction; a rule about the style of all answers is understood. A turn that holds both takes the label of its last sentence.

- correction: "That is the wrong folder." / "You got the time zone wrong."
- understood: "From now on give me the short version first." / "Never read the footer of a mail aloud."

### 6. pushback / statement

pushback ("Allow me to reconsider, sir.") fits a person who contradicts or challenges something the assistant or another party proposed or claimed, and gives a reason or a counter-position ("I disagree, the cheaper one would break in a month"). statement ("I see, sir.") fits sharing a fact, a feeling, an event or a plan that holds no claim to dispute. A "but" or "no" inside a story is statement; a "but" aimed at a proposal is pushback.

- pushback: "That plan won't work, the shop closes before we arrive." / "I disagree, the second draft was clearer."
- statement: "But then the shop was closed, so we went home." / "The second draft is on my desk."

### 7. task_action / understood

understood stores a rule and nothing happens now. task_action changes or produces something now. "On it, sir." fits a request about this draft, this file or this moment; "Noted, sir." fits a standing rule. Words such as always, never, from now on, in future, whenever, every time mark understood; "this", "the", "that" with a named thing mark task_action.

- task_action: "Skip the greeting in this draft." / "Shorten the paragraph."
- understood: "From now on skip the greeting in my mails." / "Always shorten my paragraphs to three lines."

### 8. quick_question / task_lookup

task_lookup fits a question whose answer lives on the person's computer, in his mail, calendar, files, accounts or on the web today (weather, prices, news, a page): the assistant must go and read. quick_question fits a question the assistant answers from general knowledge or from the conversation itself, in a sentence or two. "Could you explain X" and "what is X" are quick_question or deep_question; "look up", "check", "search", "find" X, and anything about his own stored data, are task_lookup.

- task_lookup: "What is the forecast for Porto tomorrow?" / "How many unread mails do I have?"
- quick_question: "How many days are in a leap year?" / "What did you just say the file was called?"

### Tie rule

When two classes still fit after these tests, the class whose phrase promises the longer wait takes the row (the order from longest wait: task_delegate, task_action or task_lookup, then the classes that speak at once).

## Input and answer

The message holds one JSON list of items `{"i": int, "prev": string or null, "user": string}`. Label each item on its own. Reply with one JSON list and nothing else, one object per item in the same order, each `{"i": int, "label": str}` with a label from the list above:

[{"i": 0, "label": "statement"}, {"i": 1, "label": "go_ahead"}]
