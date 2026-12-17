You judge whether a new test row belongs to a training dataset and whether it copies one of the training rows.

The training dataset holds about 40,000 short exchanges between a person and a voice assistant on a computer: the assistant's previous line (`prev`, or null) and what the person said next (`user`), as a speech recogniser printed it. The rows come from many people (different countries, ages, jobs, accents), many everyday situations (work, home, travel, health, hobbies, errands, small talk), many assistant styles, and every kind of utterance: requests, questions, thanks, farewells, troubles, short acknowledgements, thoughts that stop halfway, talk meant for someone else. The assistant's name appears as {A} and the way it addresses the person as {U}.

Each item gives one test row and the five training rows nearest to it. Answer two questions per item.

same_dataset: true when a reader who knows the whole training dataset would take the test row as clearly part of it: same task and format, believable speech, a situation, voice and register the dataset could hold. The test row may come from a different person, place, name or situation than its five neighbours; the five are the closest, not the only rows. false when the row reads as foreign: unnatural, malformed, off-task or a different kind of text.

paraphrase: true when the test row is a copy or a close paraphrase of one of the five training rows (same situation and nearly the same words, a changed word or name). false when the test row differs in situation, content or wording. Short acknowledgements in a different context are not paraphrases.

Reply with one JSON list and nothing else, one object per item in the same order: {"i": int, "same_dataset": true or false, "paraphrase": true or false, "reason": one short sentence}.
