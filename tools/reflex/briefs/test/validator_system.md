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
statement (clarified): also covers an answer to a question the assistant just asked ("Yeah." or "Not tired at all." after "Is it racing thoughts?"), when the answer releases no proposed action.
clarify: asks Jarvis to explain, elaborate or say what he meant ("Which year did you have in mind?", "Walk me through the first choice.").
good_night: "Good night." and bedtime farewells.
goodbye: leaving, other farewells ("I am heading out, until later.", "Farewell.").
good_night / goodbye (clarified): an actual farewell. A sentence that mentions sleep or leaving without taking leave ("If I had the answer I'd be in bed by now.") is never a farewell.
sympathy: the owner shares a trouble, a complaint about his own state or day, bad news, or frustration about something that happened to him, and asks nothing ("Another sleepless night, I'm wiped out.", "The printer ate my thesis draft.", "I feel awful today."). The fitting first sound is sympathy ("I'm sorry to hear that, sir.").
silence_unfinished: the utterance stops mid-thought: ends in a filler or trailing word ("uh", "um", "so...", "and", "but", "I mean") or is cut mid-sentence.
silence_backchannel: a closing backchannel or stray fragment with nothing addressable: "okay", "yeah", "mm", "right", "got it" and the like after a result, a finished answer, an explanation or an apology, and one-to-three-word fragments with no addressee ("you", "thank you." with nothing to thank, "Mhm", "okay okay"), including words a speech recogniser invented. The assistant says nothing.
silence_not_for_me: talk addressed to someone else, text dictated for another recipient, a remark to himself, or the command "mute".

Every label is judged from the user's words in the light of the assistant's previous line.

## Reading rules

1. The label names what the person does toward the assistant, read in the light of the assistant's previous line.
2. When one utterance holds several acts, the last sentence decides: a long account that ends in a request is the request; thanks wrapped around a command ("Okay, thank you. Send it.") is the command.
3. A finished sentence is finished. An utterance whose last sentence is complete gets a speaking label, or silence_backchannel by rule 4, with or without a final full stop, however long it is. silence_unfinished is for an utterance that stops mid-thought: it ends in a thinking filler (uh, um, er, hmm, mm, like, you know, I mean, well), a trailing connector (and, but, so, because, or, which, that, then, if, with, to, the), a clause cut off, or a list that trails off. A thinking filler alone ("Um.", "Hmm.", "Mm.", "Er.") is silence_unfinished whatever mark follows it ("Mhm.", "Mm-hm." and "Uh-huh." are acknowledgements, rule 4); so is a finished sentence followed by a trailing filler ("Open the report, um.").
4. Acknowledgement and agreement words ("Yeah.", "Yes.", "Okay.", "Sure.", "Mhm.", "Mm-hm.", "Uh-huh.", "Right.", "Fine.", "Got it.", "I see.") take their label from the previous line: go_ahead when it offers or proposes an action or reads something back for approval; statement when it asks a question they answer; silence_backchannel when it reports a result, gives an answer or an explanation, apologises, greets, or is partway through reading or explaining, and when there is no previous line. An acknowledgement that adds information, a request, thanks or praise takes the label of what it adds ("Okay, thanks." is thanks; "Okay, then I'll take the boxes down tomorrow." is statement).
5. Refusal words ("No.", "Nope.", "Not now.", "No, thanks.") after an offer, proposal or read-back are stop_enough. After an open question they answer it: statement.
6. Picking one of the actions the previous line offers ("The short one." after "Shall I send the short version or the full one?") is go_ahead. Every other answer to the assistant's question (about himself, which file or person he meant, the words of a message) is statement, unless it adds a new request, which then decides by rule 2.
7. A person who volunteers a trouble, a complaint about his own state or day, or bad news gets sympathy, also when it answers a general question such as "How was your day?". When the trouble is already shared and he answers the assistant's question about it, the answer is statement.
8. A complaint that the assistant got something wrong is correction; a complaint about his day, other people or things is sympathy; a disagreement argued with reasons is pushback; a reproach about the assistant's style is understood.
9. Sleep, bed, night, bye, leaving, thanks, morning and sorry inside a sentence are plain words: good_night, goodbye, thanks and greeting need the person to take leave, thank or greet.
10. Talk for another person is silence_not_for_me: it opens with another person's name, asks something only a person present can do, is said into a phone, a radio, a call or a game, or to an animal. So are dictated text with no instruction around it, reading aloud, a remark aimed at himself or at an object ("Come on, you rusty thing, open."), "mute" and "that wasn't for you". The same content addressed to the assistant ("Tell Emre the van is here.", "Text Saima: ...") is a task. Thinking aloud in complete sentences is statement.
11. The assistant's name alone ("{A}.", "{A}?", "Hey {A}.") is presence_check. The name followed by a filler or a cut-off is silence_unfinished.

## Input and answer

The message holds one JSON list of items `{"i": int, "prev": string or null, "user": string}`. Label each item on its own. Reply with one JSON list and nothing else, one object per item in the same order, each `{"i": int, "label": str}` with a label from the list above:

[{"i": 0, "label": "statement"}, {"i": 1, "label": "go_ahead"}]
