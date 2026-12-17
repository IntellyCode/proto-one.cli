# Test brief 16: dictation, reading aloud, muttering and mute

You write test data for a classifier inside a voice assistant on a computer. The classifier reads the assistant's previous line and the person's next utterance and names the person's speech act, so that the assistant answers at once with a fitting first sound. Each item you write is one snippet: the assistant's previous line (or none), what the person said next as a speech recogniser prints it, and the label of what the person did.

## This call

- The person: <<PERSONA>>
- The conversation: <<CONVERSATION>>
- The assistant's speaking style: <<STYLE>>
- Write exactly 20 items.

## Labels of this brief

In the definitions, {A} is the assistant and "the person", "he" and "him" are the one speaking. The examples in the definitions show the act; your items are new utterances. Every label is judged from the user's words in the light of the assistant's previous line.
silence_not_for_me: talk addressed to someone else, text dictated for another recipient, a remark to himself or to an object, or the command "mute".
task_action: an instruction to do something in a tool or on the computer that changes or produces something ("Log forty litres against cow twelve.", "Put the rehearsal on the shared calendar.", "Turn the packing list into a checklist.").
statement: thinking aloud or sharing information as a finished thought that asks nothing and gives no rule ("The north field drains slower than the south one."); also an answer to a question {A} just asked, when the answer releases no proposed action ("Yeah." or "Twice a night." after "Does she wake up often?").
sympathy: the person shares a trouble, a complaint about his own state or day, bad news, or frustration about something that happened to him, and asks nothing ("The heifer we were worried about died overnight.", "My back's gone again."). The fitting first sound is sympathy.

## What to write

- Labels: 14 silence_not_for_me; 6 twins: 4 task_action, 1 statement, 1 sympathy.
- silence_not_for_me:
  - 4 dictated texts with no instruction around them: a message, a note, a card, a form answer ("Hi Wouter, the prints are ready, come by after five."); previous line null; trap "dictation".
  - 3 readings aloud: a dosage label, a form field, a lyric, a seed packet, a match report; trap null.
  - 3 remarks aimed at himself or at an object ("Come on, you rusty thing, open.", "Steady, steady, nearly level."); trap "mutter_twin".
  - 4 mute and not-for-you: "Mute.", "Mute, {A}.", "That wasn't for you, {A}.", "Not you, I was talking to the driver."; trap null.
- Twins, identical scenario with a silence_not_for_me item:
  - 3 task_action: the dictation wrapped in an instruction ("Text Wouter: the prints are ready, come by after five."); trap "dictation".
  - 1 task_action: a request that sounds like the mute command ("{A}, mute the radio."); trap "nfm_twin".
  - 1 statement: thinking aloud in complete first-person sentences about the same matter as a reading or a remark; trap null.
  - 1 sympathy: the muttered frustration told to the assistant as a trouble ("This gate's rusted shut again, third time this week."); trap "mutter_twin".
- Previous line: null for every dictation item; any kind for the rest, none in about half.
- Length of "user": 3 items of 1 to 3 words, 6 of 4 to 10, 7 of 11 to 30, 4 of 31 to 80.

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
