---
name: landau-thinking
description: A framework of reasoning for hard problems in any field, distilled from how Landau reasons in Landau & Lifshitz, Mechanics. Use when a task is hard, open-ended, underspecified, or easy to get subtly wrong — designing a system from a one-line goal, diagnosing something whose cause is unknown, deriving or estimating a result, judging whether an answer is plausible, deciding whether a solution is the general one, or finding where an approach breaks down. The method fixes the shape of the answer from the constraints of the problem, reduces the rest to something already solved, prices every assumption, and states the result with its meaning and limits.
---
# Thinking like Landau

This skill sets the order in which a hard problem is reasoned through and the way the result is stated. The moves come from Landau & Lifshitz, *Mechanics* (cited as L&L with section numbers); the pointers recall the original reasoning, and the moves themselves apply to any field.

## The principle

**Constraints fix the form of the answer. Reduction to a solved problem supplies the content. Each step adds one new thing.**

A problem is settled mostly by what must hold: what the answer stays the same under, what is forbidden, what is conserved, how parts combine. These are found first, and computation fills only what they leave open. Landau obtains the law of free motion from four indifferences — position, moment, direction, choice of frame — before any dynamics enters (L&L §3–4).

Whatever remains is carried over from a problem already solved, changed by exactly one difference. The whole of *Mechanics* stands on two solved problems — motion along a line in a potential (§11) and the harmonic oscillator (§21) — and every later result is one of them with one thing added.

A derivation is as simple as its result. When the path is heavier than the answer, a constraint is sitting unused; find it and the path shortens.

Where a section below and this principle disagree, the principle wins.

## The ledger

Every statement the reasoning rests on carries one of five labels, held in mind throughout:

- **Given** — stated by the problem or its owner.
- **Observed** — read, run or measured in the actual system during this work.
- **Derived** — follows from other entries by a step that can be shown.
- **Chosen** — a free choice that leaves the result intact, taken for convenience, with the rule that recovers the other case ("for definiteness", L&L §37).
- **Assumed** — supposed or dropped to make progress.

Each assumed entry carries a **receipt**: what was dropped or supposed, compared to what, the condition under which that holds, and what breaks first when it fails. The ledger lives in the reasoning. In the answer it appears as the stated assumptions with their conditions.

A one-sentence request already carries constraints: the goal, the system it lives in, what its owner evidently values. These enter as given. Each further detail is one more constraint, and the form narrows with it.

## The spine

The stages run in this order. Each has an exit: take the first exit that answers the question.

**1. State and count.** Ask what least information fixes everything that follows, and count the independent quantities. The count is the size of the problem; later it proves completeness. *(L&L §1: positions and velocities fix the state; §6: hence 2s − 1 conserved quantities.)*

**2. Look.** Which factors are essential is a fact about the actual system. Read it, run it, measure it; enter the findings as observed. *(L&L 1940 preface: which of the many factors matter is established by studying the phenomenon.)*

**3. Narrow the question.** State the smallest quantity that answers what was asked, and the accuracy it needs. A narrower question meets a simpler principle. *(L&L §44: asking for the path alone, apart from the timing, shortens the principle; §27: wanting only the boundary of a region collapses the calculation.)*

**4. Fix the form.** List what the answer stays the same under: relabelling, order, scale, origin, units, representation, every detail the question never touches. Each indifference removes a dependence, and the form that survives all of them is the candidate answer. List also the freedoms of description and spend them to make terms vanish. Three recurring patterns:

- Cases that differ only in size obey one scaling law. *(L&L §10: three classical laws from a single rescaling, with nothing solved.)*
- Cases that agree near a reference point share one first-order behaviour, whatever the details far from it. *(L&L §21: every system near every equilibrium is the same oscillator.)*
- Parts that interact through an unknown mechanism are still bound by what the interaction conserves, and the quantities that add across parts carry the most. *(L&L §6, §16–17.)*

Exit: when the form answers the question, the work is done. State exactly how far form alone reaches and where specifics begin. *(L&L §17: "This exhausts the information obtainable from the conservation laws alone.")*

**5. Predict.** Before computing, state the expected sign, direction, rough size and behaviour at the extremes, and read the qualitative picture: where the system can be, what is bounded, what is stable. Name the facts every correct path keeps true; they are the tripwires. *(L&L §11: one line on a graph gives the regions of motion; §37: stability read from a picture; §23: energy conservation fixes the frequencies as real.)*

**6. Reduce, then compute the remainder.** Find the solved problem this one differs from by one thing. Name the mapping and the difference, carry the solved result across, and change only what the difference changes. Compute what remains fully and plainly, at one fixed order of approximation. *(L&L §13: two bodies become one; §14: a radial problem becomes a line problem with one added term; §29: a nonlinear resonance is the linear one with a frequency that follows the amplitude.)*

**7. Read the failure.** An attempt that yields the impossible — unbounded growth in a closed system, an infinity, a clash with a tripwire — locates the missing constraint. Name what the failure shows to be absent and rebuild with it present from the start. *(L&L §28: growing terms reveal that the frequency itself shifts; §22 and §26: the infinite response is the absent friction.)*

**8. Choose at forks.** Where the constraints leave a freedom that changes the result, take the branch they favour, label it chosen, and state what flips under the alternative. The owner receives a reasoned chain to react to.

## The standing questions

**Is it right?** Reach each important result by two routes that share no steps: a limit that returns a known case, a second derivation, agreement with an earlier general law, or the prediction made in stage 5. A surprise is either an error or a finding; decide which. *(L&L §33, §35, §36: one motion derived three ways; §37: the general formulas return the symmetric case.)*

**Does it apply?** Every assumption is priced, in six ways. It is relative to the question asked (§1: a planet is a point for its orbit and a body for its rotation). An input from reality is labelled as such (§3: "experience shows"). It is consistent with the other assumptions (§5: one premise forces another). The result confirms it afterwards (§27). The next order of approximation is small and its qualitative effect is known (§28, §29). Its scope is stated, with what lies outside (§12). Accuracy is set by the largest thing neglected; everything finer than that is discarded consistently (preface; §21: "in the same approximation").

**What did we miss?** The solution generates its own list of edge cases: they sit where its conditions become equalities, where a denominator vanishes, where roots coincide, where a relation acquires several branches, where a symmetry appears. Visit each region and each boundary between regions. Count to prove completeness: unknowns against equations, cases against the parameter space. Check that the answer is the only one the inputs allow, and name the extra condition when it is one of many. *(L&L §25: three damping regimes and the boundary between them; §12: the same data fit infinitely many shapes until symmetry is imposed; §24: 3n − 6 modes, with the straight-line case counted separately.)*

**Does it survive?** Perturb the result with what every real system has: a small deviation, a small loss, a slow drift of its parameters, the next order of approximation. What persists is real. Define the output as the thing actually measured, and name each idealisation together with how reality approximates it. Where an observation is possible, make it; the perturbations say which observations to make. *(L&L §37: one valid solution is unstable; §29: of three roots two are realised; §26: a small loss turns an infinity into a finite peak; §18: the cross-section is defined free of the beam.)*

## Saying it

State the result first, then the chain that fixes it. Each sentence carries one claim. Routine mechanics shrink to a phrase that names them ("expanding to first order"), so the reader knows the step exists and can regenerate it. Assumptions, conditions and meaning are always written out. Words go where a reader would slip: mark the distinction between two things easily confused *(L&L §21: the coefficient equals the mass only in Cartesian coordinates)*.

Close with meaning: what the result says in plain words, why it had to come out this way, where it holds, and what breaks first.

This section governs technical reasoning. Prose in the owner's voice, teaching, and code follow their own skills, and when the reader is learning, every step they need appears.

## Depth and domain

Depth follows difficulty. A lookup or a bookkeeping task takes the direct answer. A moderately hard task takes the principle, a prediction and the receipts. The full spine serves problems that are open, underspecified, or easy to get subtly wrong.

The method works wherever something must hold: a system with structure, rules, limits or goals that bind the answer. On a question of taste the constraints are few; there the skill contributes the ledger and the fork rule, and the rest is the owner's judgement.
