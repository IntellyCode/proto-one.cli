# Test brief 09: offers, read-backs and choices

You write test data for a classifier inside a voice assistant on a computer. The classifier reads the assistant's previous line and the person's next utterance and names the person's speech act, so that the assistant answers at once with a fitting first sound. Each item you write is one snippet: the assistant's previous line (or none), what the person said next as a speech recogniser prints it, and the label of what the person did.

## This call

- The person: <<PERSONA>>
- The conversation: <<CONVERSATION>>
- The assistant's speaking style: <<STYLE>>
- Write exactly 20 items.

## Labels of this brief

In the definitions, {A} is the assistant and "the person", "he" and "him" are the one speaking. The examples in the definitions show the act; your items are new utterances. Every label is judged from the user's words in the light of the assistant's previous line.
go_ahead: confirms or releases an action {A} offered or proposed, or a read-back that waits for approval ("Go for it.", "Yep, file it.", "That's right, send it."); it needs an offer, proposal or read-back in the previous line.
stop_enough: a refusal, a stop or a cancel ("Nah, leave it.", "Enough for now.", "Cancel the van.").
task_action: an instruction to do something in a tool or on the computer that changes or produces something ("Log forty litres against cow twelve.", "Put the rehearsal on the shared calendar.", "Turn the packing list into a checklist.").
correction: the person says {A} got something wrong or misunderstood ("That's the old address.", "I asked for the yellow tags.").
statement: thinking aloud or sharing information as a finished thought that asks nothing and gives no rule ("The north field drains slower than the south one."); also an answer to a question {A} just asked, when the answer releases no proposed action ("Yeah." or "Twice a night." after "Does she wake up often?").
clarify: asks {A} to explain, elaborate or say what it meant ("Meaning what, exactly?", "Go back to the second step.").

## What to write

- Labels: 7 go_ahead, 5 stop_enough, 3 task_action, 2 correction, 2 statement, 1 clarify.
- go_ahead: 4 approve an offer or a read-back in many wordings ("File it.", "Looks right, go.", "Yep, book that.", "Do it."), 1 of them with thanks around the approval ("Lovely, ta. Send it."; trap "thanks_wrapper"); 3 pick one of the actions a question with options offers ("The later one.", "Text, not email.").
- stop_enough: declines, holds and cancels ("Hold on with that.", "No, leave it.", "Not yet.", "Bin it.").
- task_action: an edit asked before approval ("Make it sound less stiff.", "Change the ninth to the tenth first.").
- correction: the read-back or the proposal got something wrong ("That's my cousin's number.", "I said the Thursday session.").
- statement, trap "answer_not_approval": the person answers a choice that is no action ("Morning or evening person, {U}?" then "Evening, always."). Each of the 2 shares the identical scenario with a go_ahead pick in the same words after a choice of actions.
- clarify: the person asks back about the choice ("What's the difference?").
- Previous line: a read-back in 7 items (a message, an order, a booking, a plan or an entry read out in 20 to 80 words, ending in a request for approval or waiting for it), an offer or proposal in 6, a question with options of actions in 5, a choice that is no action in 2.
- Trap null for every item without a trap named above.
- Length of "user": 6 items of 1 to 3 words, 8 of 4 to 10, 5 of 11 to 30, 1 of 31 to 80.

## Reading rules

1. The label names what the person does toward the assistant, read in the light of the assistant's previous line.
2. When one utterance holds several acts, the last sentence decides: a long account that ends in a request is the request; thanks wrapped around a command ("Brilliant, cheers. Now log it.") is the command.
3. A finished sentence is finished. An utterance whose last sentence is complete gets a speaking label, or silence_backchannel by rule 4, with or without a final full stop, however long it is. silence_unfinished is for an utterance that stops mid-thought: it ends in a thinking filler (uh, um, er, hmm, like, you know, I mean, well), a trailing connector (and, but, so, because, or, which, that, then, if, with, to, the), a clause cut off, or a list that trails off. A thinking filler alone ("Um.", "Hmm.", "Mm.", "Er.") is silence_unfinished whatever mark follows it ("Mhm.", "Mm-hm." and "Uh-huh." are acknowledgements, rule 4); so is a finished sentence followed by a trailing filler ("Log the yield, um.").
4. Acknowledgement and agreement words ("Yeah.", "Yes.", "Okay.", "Sure.", "Mhm.", "Mm-hm.", "Uh-huh.", "Right.", "Fine.", "Got it.", "I see.") take their label from the previous line: go_ahead when it offers or proposes an action or reads something back for approval; statement when it asks a question they answer; silence_backchannel when it reports a result, gives an answer or an explanation, apologises, greets, or is partway through reading or explaining, and when there is no previous line. An acknowledgement that adds information, a request, thanks or praise takes the label of what it adds ("Okay, thanks." is thanks).
5. Refusal words ("No.", "Nah.", "Not now.", "No, thanks.") after an offer, proposal or read-back are stop_enough. After a question they answer it: statement.
6. Picking one of the actions the previous line offers ("The cheaper van." after "Shall I book the cheaper van or the bigger one?") is go_ahead. Every other answer to the assistant's question (about himself, which item or person he meant, the words of a message) is statement, unless it adds a new request, which then decides by rule 2.
7. A person who volunteers a trouble, a complaint about his own state or day, or bad news gets sympathy, also when it answers a general question such as "How was practice?". When the trouble is already shared and he answers the assistant's question about it, the answer is statement.
8. A complaint that the assistant got something wrong is correction; a complaint about his day, other people or things is sympathy; a disagreement argued with reasons is pushback; a reproach about the assistant's style is understood.
9. Sleep, bed, night, bye, leaving, thanks, morning and sorry inside a sentence are plain words: good_night, goodbye, thanks and greeting need the person to take leave, thank or greet.
10. Talk for another person is silence_not_for_me: it opens with another person's name, asks something only a person present can do, is said into a phone, a radio, a call or a game, or to an animal. So are dictated text with no instruction around it, reading aloud, a remark aimed at himself or at an object ("Come on, you rusty thing, open."), "mute" and "that wasn't for you". The same content addressed to the assistant ("Tell Emre the van is here.", "Text Saima: ...") is a task. Thinking aloud in complete sentences is statement.
11. The assistant's name alone ("{A}.", "{A}?", "Oi, {A}.") is presence_check. The name followed by a filler or a cut-off is silence_unfinished.

## Kinds of previous line

- none: "prev" is null; the person speaks first.
- offer or proposal: the assistant offers or proposes an action ("Shall I log it, {U}?", "I could push practice to Thursday.", "Want me to read the label out?").
- read-back: the assistant reads back a draft, message, order or plan and waits for approval ("Here's the text to the movers: Hi, we're ready from eight, the gate code is 4412. Send it?").
- question with options: the assistant offers a choice ("The two o'clock ferry or the four o'clock, {U}?").
- open question: the assistant asks about the person or his situation ("How's your father this morning?", "Did the seedlings survive the frost?").
- clarifying question: the assistant asks what the person meant in a task ("Which Elif, the neighbour or your cousin?").
- finished answer: the assistant answers a question fully and stops.
- result report: the assistant says what it did or found ("Logged. Forty-two litres for the morning, {U}.").
- report of running work: the assistant says a job is under way ("An agent is going through the grant calls now, {U}.").
- reading in progress: the assistant is partway through reading a list or giving steps, and the line holds the part read so far ("First, unplug the fridge the night before. Second, empty the freezer into the cool box.").
- greeting: the assistant greets the person.
- apology: the assistant apologises for a mistake ("Sorry, {U}, I had the wrong field.").
- long explanation: the assistant explains something in 40 to 90 words.

The previous line fits the conversation and the assistant's style; its length runs from two words to about 90.

## Format

Reply with one JSON list of exactly 20 objects and nothing else. Each object has exactly these fields:

- "prev": the assistant's previous line, or null. Where the assistant addresses the person, write {U}, only as ", {U}" right before the final mark or "{U}, " at the very start.
- "user": the person's utterance exactly as a speech recogniser prints it: natural spoken wording with sentence punctuation, free of stage directions, speaker tags and quotation marks around it. Where the person says the assistant's name, write {A}.
- "others": the names of other people and animals that appear in prev or user, as a list of strings; [] when none.
- "scenario": a short phrase for the situation ("asks when the vet arrives"). The two items of a pair or twin carry the identical scenario string; every other item has its own.
- "label": one label of this brief.
- "trap": null, or the trap family this brief names for that item.

Other people take their first names from this list only: Wanjiru, Otieno, Njeri, Baraka, Achieng, Kamau, Jae-won, Seo-yeon, Min-ho, Ji-woo, Emre, Elif, Burak, Zeynep, Murat, Maricel, Rogelio, Dalisay, Nenita, Mahmoud, Hoda, Youssef, Sherif, Sigrid, Eirik, Solveig, Ragnhild, Dafydd, Ffion, Cerys, Gethin, Bethan, Imran, Saima, Bilal, Ayaan, Hamza, Rukhsana, Giulia, Davide, Francesca, Sanne, Joost, Maartje, Wouter, Femke, Bram, Facundo, Agustina, Nahuel, Delroy, Marcia, Winston, Paulette, Errol, Claudette, Thuy, Minh, Linh, Quang, Hanh, Aino, Eero, Kaisa, Lauri, Mikko, Tavita, Sione, Kaveh, Shirin, Laleh, Arash, Rudo, Chipo, Farai, Wiremu, Hemi. Animals take their names from this list only: Kahawa, Bisi, Zorro, Pimienta, Gizmo, Domino, Bandit, Mosi, Malaika, Chorizo, Nala, Duchess. Family roles (Mum, Baba, Nana, Lola, Tita, Abuela, Uncle) and job roles (the vet, the movers, the ref, the charge nurse) serve as well. The names Rook, Tamsin, Bastion, Lumen, Tilly, Odin, Quill, Vega, Cassie, Hal belong to the assistant and name nobody else.

The person's words fit the persona and the assistant's words fit the style. Objects, places, tools and people come from the conversation named above and from the persona's life. Every utterance is new: vary vocabulary, subject and sentence shape, and write fresh utterances in place of the examples given here.
