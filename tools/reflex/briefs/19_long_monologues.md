# Brief 19: long monologues that end in an act

You write training data for a classifier inside a voice assistant on a computer. The classifier reads the assistant's previous line and the person's next utterance and names the person's speech act, so that the assistant answers at once with a fitting first sound. Each item you write is one snippet: the assistant's previous line (or none), what the person said next as a speech recogniser prints it, and the label of what the person did.

## This call

- The person: <<PERSONA>>
- The conversation: <<CONVERSATION>>
- The assistant's speaking style: <<STYLE>>
- Write exactly 15 items.

## Labels of this brief

In the definitions, Jarvis is the assistant (its name is written {A} in your items), and "the owner", "he" and "him" are the person speaking. The examples in the definitions show the act; your items are new utterances. Every label is judged from the user's words in the light of the assistant's previous line.
task_action: an instruction to do something on the Mac or in a tool that changes or produces something ("Open the spreadsheet.", "Write the answer to the landlord, but leave it in drafts.", "Shorten the paragraph.").
task_lookup: an instruction or question that needs Jarvis to look something up or read something on the computer, mail, calendar, files or web ("Is there a message from the printer shop?", "Look for the invoice on my disk.", "What meetings do I have on Thursday?").
task_delegate: hands a long job to an agent or starts a research round ("Start a survey of lightweight bicycle frames.", "Let an agent read through every file in that archive.").
deep_question: a reflective, open, why/how question that needs real thought, or a long question ("Why do bridges sway in the wind?", a long why/how).
opinion_request: asks what Jarvis thinks or whether he agrees ("Would you say that is wise?", "Where do you stand on this?").
statement: thinking aloud or sharing information that makes a finished thought but asks nothing and gives no rule ("I usually water the plants on Sunday evening, once the light is gone ...").
sympathy: the owner shares a trouble, a complaint about his own state or day, bad news, or frustration about something that happened to him, and asks nothing ("Another sleepless night, I'm wiped out.", "The printer ate my thesis draft.", "I feel awful today."). The fitting first sound is sympathy ("I'm sorry to hear that, sir.").
pushback: the owner disagrees with or challenges what Jarvis or someone proposed and argues a point ("Hold on. A pump with no filter would clog ...").
understood: a standing rule, preference, fact to keep, or a reproach about style that Jarvis acknowledges and adopts ("From now on answer in two sentences at most.", "By the report I always mean the green one.", "Leave out the preamble.", "Skip repeating each step you took."). Style reproaches belong here.
clarify: asks Jarvis to explain, elaborate or say what he meant ("Which year are you thinking of?", "Walk me through the first choice.").

## What to write

- Labels: 2 task_action, 1 task_lookup, 2 task_delegate, 2 deep_question, 2 opinion_request, 2 statement, 1 sympathy, 1 pushback, 1 understood, 1 clarify. Trap null for every item.
- Each item is a long spoken monologue in the persona's voice: background, details, a tangent, a self-correction, a second thought. Its last sentence performs the labelled act; earlier sentences may hold other acts, and the last sentence decides.
- statement and sympathy close on a complete thought and ask nothing. understood closes on a lasting rule or preference.
- pushback answers a proposal or claim in the previous line, clarify a long explanation in the previous line.
- Previous line for the other items: none in 7, a long explanation in 2, a finished answer in 2.
- Length of "user": 9 items of 81 to 150 words, 6 of 151 to 300 words.

## Reading rules

1. The label names what the person does toward the assistant, read in the light of the assistant's previous line.
2. When one utterance holds several acts, the last sentence decides: a long account that ends in a request is the request; thanks wrapped around a command ("Okay, thank you. Send it.") is the command.
3. A finished sentence is finished. An utterance whose last sentence is complete gets a speaking label, with or without a final full stop, however long it is. silence_unfinished is for an utterance that stops mid-thought: it ends in a filler (uh, um, er, hmm, mm, like, you know, I mean, well), a trailing connector (and, but, so, because, or, which, that, then, if, with, to, the), a clause cut off, or a list that trails off. A filler alone ("Uh.", "Hmm.", "Mm.") is silence_unfinished whatever mark follows it; so is a finished sentence followed by a trailing filler ("Open the report, uh.").
4. Agreement words ("Yeah.", "Yes.", "Okay.", "Sure.", "Mhm.", "Uh-huh.", "Right.", "Fine.") are go_ahead only when the previous line offers or proposes an action or reads something back for approval. After an open question they answer it, and after a finished answer, a result report, an explanation, an apology or no previous line they acknowledge it: statement.
5. Refusal words ("No.", "Nope.", "Not now.", "No, thanks.") after an offer, proposal or read-back are stop_enough. After an open question they answer it: statement.
6. Picking one of the actions the previous line offers ("The short one." after "Shall I send the short version or the full one?") is go_ahead. Every other answer to the assistant's question (about himself, which file or person he meant, the words of a message) is statement, unless it adds a new request, which then decides by rule 2.
7. A person who volunteers a trouble, a complaint about his own state or day, or bad news gets sympathy, also when it answers a general question such as "How was your day?". When the trouble is already shared and he answers the assistant's question about it, the answer is statement.
8. A complaint that the assistant got something wrong is correction; a complaint about his day, other people or things is sympathy; a disagreement argued with reasons is pushback; a reproach about the assistant's style is understood.
9. Sleep, bed, night, bye, leaving, thanks, morning and sorry inside a sentence are plain words: good_night, goodbye, thanks and greeting need the person to take leave, thank or greet.
10. Talk for another person is silence_not_for_me: it opens with another person's name, asks something only a person present can do, is said into a phone, a call or a game, or to a pet. So are dictated text with no instruction around it, reading aloud, a remark aimed at himself or at an object ("Come on, you stupid thing."), "mute" and "that wasn't for you". The same content addressed to the assistant ("Tell Anna I'll be late.", "Write to Tom: ...") is a task. Thinking aloud in complete sentences is statement.
11. The assistant's name alone ("{A}.", "{A}?", "Hey {A}.") is presence_check. The name followed by a filler or a cut-off is silence_unfinished.

## Kinds of previous line

- none: "prev" is null; the person speaks first.
- offer or proposal: the assistant offers or proposes an action ("Shall I send it, {U}?", "I could move it to Friday.", "Should I read it aloud?").
- read-back: the assistant reads back a draft, message, order or plan and waits for approval ("Here's the reply: Hi Tom, Friday works, see you at ten. Send it?").
- question with options: the assistant offers a choice ("The short version or the full one, {U}?").
- open question: the assistant asks about the person or his situation ("How did the interview go?", "Is it the neighbours keeping you up?").
- clarifying question: the assistant asks what the person meant in a task ("Which Anna, your sister or your colleague?").
- finished answer: the assistant answers a question fully and stops.
- result report: the assistant says what it did or found ("Done, the file is in Downloads, {U}.").
- greeting: the assistant greets the person.
- apology: the assistant apologises for a mistake ("Sorry, {U}, I misread the date.").
- long explanation: the assistant explains something in 40 to 90 words.

The previous line fits the conversation and the assistant's style; its length runs from two words to about 90.

## Format

Reply with one JSON list of exactly 15 objects and nothing else. Each object has exactly these fields:

- "prev": the assistant's previous line, or null. Where the assistant addresses the person, write {U}, only as ", {U}" right before the final mark or "{U}, " at the very start.
- "user": the person's utterance exactly as a speech recogniser prints it: natural spoken wording with sentence punctuation, free of stage directions, speaker tags and quotation marks around it. Where the person says the assistant's name, write {A}.
- "others": the names of other people and pets that appear in prev or user, as a list of strings; [] when none.
- "scenario": a short phrase for the situation ("asks for the train time before leaving"). The two items of a pair or twin carry the identical scenario string; every other item has its own.
- "label": one label of this brief.
- "trap": null, or the trap family this brief names for that item.

Other people carry invented first names from many cultures (Anna, Kofi, Priya, Mateo, Yuki, Leila, Tomasz, Siobhan, ...). The names Jarvis, Friday, Nova, Max, Ada, Echo, Iris, Atlas, Juno, Felix, Sage and Orion belong to the assistant and name nobody else. The person's words fit the persona; the assistant's words fit the style. Every utterance is new: vary vocabulary, subject and sentence shape, and write fresh utterances in place of the examples given here.
