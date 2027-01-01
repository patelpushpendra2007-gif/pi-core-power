# PCP Web Tutor v1

This is a small supervised English and Roman Hindi topic classifier for Web Practice.
It runs inside the Python app and maps a question to a written explanation and example.
General chat still uses the existing providers. Their weights stay unchanged.

## Data and scope

The three files contain original, manually specified practice prompts authored for this model.
They contain no user conversations, scraped datasets or production logs. Each topic has
12 training prompts, two validation prompts and four test prompts. The additional `other`
class covers questions outside the lesson set. The trainer rejects empty or duplicate
normalized prompts across splits.

| Split | Topic prompts | Other | Total | Purpose |
| --- | ---: | ---: | ---: | --- |
| [Training](train.json) | 288 | 36 | 324 | Fit weights |
| [Validation](validation.json) | 48 | 16 | 64 | Select score and separation thresholds |
| [Test](test.json) | 96 | 24 | 120 | Measure performance after training |

The model uses unit-length word, word-pair and character trigram features. Multinomial
logistic regression starts with zero weights. Shuffled stochastic gradient descent fits
the weights for 24 passes with seed 147. Validation rewards correct lessons and charges
five times as much for a wrong lesson. Low scores or closely competing topics trigger
abstention. Scores are internal ranking signals.

## Results and limitations

On the [held-out test](report.json), the model made 108 correct decisions out of 120
(90%). It selected the correct topic for 87 of 96 in-scope prompts and declined 21 of
24 unrelated prompts. Of the 91 lessons it selected, four were wrong. It declined eight
in-scope questions. This measures topic selection on a small authored set. It does not
measure correctness of free-form answers or performance on real user traffic.

Short or ambiguous queries, spelling variations and multiple topics can confuse the model.
The [lesson text](../../pcp/tutor/lessons.json) is written separately. The model runs on
concept questions in Web Practice. Calculations use the existing calculation path.
The base classifier does not call external services. Incoming questions never
automatically update the shared training set. The figures above exclude generated lessons.

## Personal model training

The evaluation above measures the common classifier before personalization. Web Studio
also trains a separate topic classifier per learning profile. A base prediction is eligible for
automatic learning when its score is at least 0.90 and at least two terms overlap with
the selected lesson, with more overlap than any competing lesson. This is a heuristic
that can still make mistakes. Personal matches never become new automatic labels.

The [personal model](../../pcp/tutor/personal.py) learns a logistic regression weight
for each observed word ID and topic pair. For a given word, each label competes against
all other labels that contain that word. Explicit corrections have three times the
weight of automatic examples. Twelve gradient steps optimize regularized binary cross
entropy per pair. Unseen pairs contribute zero. The score for a topic is the mean
of the word weights in a question. A prediction needs two positive words, two-thirds
coverage, score at least 1.1 and a lead of 0.35 over the next topic.

Exact saved labels can be reused directly. When the complete set fits in the browser
cache, a cosine nearest-neighbor match can also suggest a label. The shared model still
checks automatic hints. A personal prediction is never used as a new automatic label.
The browser rebuilds local weights on reload from examples. No scheduled job is needed.

When auto-learning is enabled, a weak or missing base prediction can trigger a
plain-text bilingual draft and a separate review by the configured provider. The
browser saves accepted cards under a topic ID derived from the title. On subsequent
matches it sends the saved card with the topic hint. These cards never invoke tools.

Learning is scoped to the browser and role until a user starts or joins a private
profile. Paired browsers upload batches of up to 400 changes, cache a page of up to
180 examples and send word IDs to score against all saved weights. On a change the
server refits from current labels, then publishes the complete model and examples in
one compressed revision. Old profiles migrate on their next sync. A failed fit does
not replace the previous revision. Removing examples also removes their contribution.
Profile size and refit time grow with the dataset. [Device sync](../../README.md#device-sync)
describes deployment requirements and practical limits.

## Rebuild from the repository root

Use the project's existing Python environment. There are no additional training dependencies.

```sh
python -m scripts.train_web_tutor --validation-only --verbose
python -m scripts.train_web_tutor --check
python -m pytest tests/test_web_tutor.py -q
```

The validation command leaves the test set and saved files untouched. The check command
rebuilds and compares [the saved weights](../../pcp/tutor/weights.json) and the report.
Use Python 3.12 for exact reproduction of the original build.

To extend the vocabulary, add independently phrased labeled examples to the training set.
For a new topic, supply the corresponding lesson in both languages and separate validation
and test prompts. Tune using validation only and keep a fresh holdout for subsequent releases.
After reviewing changes, run `python -m scripts.train_web_tutor` to replace the weights and report.
Restart the app or redeploy so the process loads the new model.
