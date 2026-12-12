# Bisim

**Verify that a web migration preserves the operations your users depend on.**

Two checkouts show **$90**. One saves **$100**. Bisim is designed to run the same operation on both versions, read what each one actually stored, and show the first confirmed difference.

![English design mockup of wholesale checkout. Both screens show $90. The candidate saves $100 at the Save step.](docs/design/figures/comparison.png)

**Project status** · PRD 0.4 and implementation plan. The image is a design mockup with synthetic data. There is no released verifier or CLI yet.

## How verification will work

1. **Choose the operation.** Your team picks the target stack and agrees on rules, such as exactly one order for USD 90.
2. **Run both versions.** Each version has its own environment, UI or HTTP actions, and authorized reader. A developer or agent changes the candidate.
3. **Review the evidence.** The same comparator checks normalized values. Missing required evidence blocks approval. A human decides whether to merge.

The [first pilot](docs/product/pilot.md) follows a Next.js store moving from Pages Router to App Router. A separate [Python-to-TypeScript experiment](docs/product/compatibility.md) tested different storage formats in two synthetic stores. Real cross-language support requires [A8](docs/product/acceptance.md#delivery-tests) for each advertised combination.

[Read the PRD](docs/README.md) · [Explore the five phases](docs/implementation.md) · [View the mockups](docs/design/viewer.md)

## Contribute

Use Python 3.10 or later to check the documentation locally. No packages or credentials are required.

```sh
python -I scripts/context.py
python -I -m unittest discover -s tests -v
```

Read the [contribution guide](CONTRIBUTING.md) and [code of conduct](CODE_OF_CONDUCT.md). For questions, see [support](SUPPORT.md). Report sensitive issues [privately](SECURITY.md).

[MIT license](LICENSE)
