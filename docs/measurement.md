# How the score works

## The method

This is ordinary adaptive testing with one adjustment for guessing.

A person has a level `t`. A question has a difficulty `b` and a chance `c` of being guessed. The
chance of a right answer is

```
P(right) = c + (1 - c) · sigmoid(t - b)
```

`c` is 1/4 for four options, and one over the number of pickable lines for a changed-line question.

Before the first answer, `t` could be nearly anything (a normal distribution, standard deviation
1.5). Each answer shifts the odds. The next question is one that tells people near the current
estimate apart, with a preference for parts of the code and kinds of question not yet covered. It is
picked at random from the best four, so two people sitting the same exam see different questions. A
sitting ends at the limit you set, or after six questions if the range is already 25 points wide or
less.

**The score** is the share of all the questions this code supports that someone at that level would
*know*. Guessing is taken out. **The range** holds that share with 90% probability.

**The verdict** is read from the range:

| Verdict | Rule |
|---|---|
| Knows this code | The low end is 55% or more |
| Does not know this code yet | The high end is 50% or less |
| Knows parts of this code | Neither, and the range is at most 60 points wide |
| Too early to say | Fewer than six answers, or a wider range than that |

"I don't know" counts the same as a wrong answer.

## Does it work?

`python bench/simulate.py` sits thousands of simulated exams on this repository's own code. The
simulated people have a known level, so the result can be compared with the truth.

**The range is honest.** It should hold the truth 90% of the time. The difficulties are estimates, so
the second row of each pair makes them wrong by a typical 1 logit (enough to turn a 50% question into
a 73% one) and checks again. 400 people per row.

| Questions | Difficulties off by | Truth inside the range | Average error | Average range width |
|---|---|---|---|---|
| 6 | 0 | 90% | 14 points | 54 points |
| 6 | 1 logit | 90% | 13 points | 54 points |
| 10 | 0 | 88% | 11 points | 45 points |
| 10 | 1 logit | 92% | 11 points | 46 points |
| 15 | 0 | 92% | 9 points | 38 points |
| 15 | 1 logit | 89% | 9 points | 39 points |

**Guessing does not pass**, and knowing the code usually does.

| Person | Questions | Knows it | Knows parts | Does not know it |
|---|---|---|---|---|
| Guesses everything | 10 | 0% | 11% | 89% |
| Guesses everything | 15 | 0% | 3% | 97% |
| Knows half the answers | 10 | 6% | 85% | 9% |
| Knows half the answers | 15 | 7% | 82% | 11% |
| Knows 80% | 10 | 53% | 47% | 0% |
| Knows 80% | 15 | 73% | 27% | 0% |
| Knows 95% | 10 | 94% | 6% | 0% |
| Knows 95% | 15 | 98% | 2% | 0% |

A separate run of 4,000 people who only guess passed none of them.

So use 15 or more questions when the result matters. Even then the range is wide. Two people whose
ranges overlap have not been told apart.

## What this does not show

- **The people are simulated.** They follow the model the score assumes. The table shows the
  arithmetic is sound. Whether the questions measure understanding needs a study with real people, and
  nobody has done one.
- **The difficulties are informed guesses.** `BASE_DIFFICULTY` in `questions.py` says, for example,
  that finding a changed line is harder than naming a function. Real answers could replace those
  numbers.
- **Reading skill counts.** A strong programmer can sometimes find a changed line in code they have
  never seen, because the change makes no sense. Comments and docstrings are hidden when the question
  is a function's name, and wrong options are chosen to be tempting, but a stranger will not always
  score zero.
- **The score is about this project.** 60% on one repository and 60% on another are not the same
  achievement.
