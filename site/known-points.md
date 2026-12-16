# Known points in AGRIBALYSE 4.0

Before you report a difference, look here. The first part lists what ADEME corrected in 4.0, and the second what we checked in its export. The third lists where the rebuild in this repository still differs from ADEME's results, and the cause where it is known.

## What ADEME corrected in 4.0

**Packaging of seven foods** (CIQUAL 26232, 26013, 25998, 26037, 26034, 27029 and 9901). The inventory and the results of 4.0 hold the corrected packaging, and ADEME's report on what changed in 4.0, part of [the release](https://doi.org/10.57745/8DDAKF), describes the corrections. The rebuild gives ADEME's climate result for all seven within 0.5%.

**Eggs, quinoa and Bleu-Blanc-Cœur.** With 3.2, ADEME had withdrawn the farm-gate results for eggs and the Bleu-Blanc-Cœur entries for pork, eggs and poultry, and had flagged an error in the quinoa inventory. The farm tables of 4.0 list eggs again, conventional, organic and Bleu-Blanc-Cœur, and the Bleu-Blanc-Cœur rows for pork and poultry. In the report's comparison of the two releases, the climate result of quinoa is 67% lower in 4.0.

## What we checked in the export

**Allocation.** A user of openLCA once reported allocation messages for an older release. In ADEME's export of 4.0 in this repository, we checked every allocation share that is written as a number: they add up to 100% in each process.

## Where the rebuild differs

The shares count the foods within 5% of ADEME's published result in [the build of 16 December](build.md#the-last-run). **Comparison**, in the Build navigation, shows all 19 indicators for each food.

- **Water use** is within 5% for 9.2% of the foods, and most are above ADEME. ADEME's method gives each water flow the factor of its region, for water taken and for water released, and none to water that evaporates. The import gives every flow one factor, whatever the region of the process.
- **Freshwater ecotoxicity** is within 5% for 79.2% of the foods, and **mineral and metal resources** for 93.0%; most of the others are above ADEME. ADEME calculated its results with the SimaPro version of EF 3.1, which gives no factor to some substances that the import's factor table scores. Kaolin, a clay sprayed on fruit trees, is the clearest case: it puts the freshwater ecotoxicity of pears at 27 times ADEME's result.
- **Carcinogenic toxicity** is within 5% for 83.8% of the foods. Nearly all of the others are below ADEME, most often fruit, vegetables and pulses.
- **Ozone depletion** is within 5% for 63.8% of the foods, and nearly all of the others are above ADEME. We have not found the cause.
- **Acidification** is within 5% for 85.2% of the foods. The rebuild is 72% above ADEME for grated carrots, 60% for the plant-based spread cheese with soybean, 56% for raw globe artichokes and 39% for lettuce.
- **Climate change** is within 5% for 2,423 of the 2,452 foods. These are the other 29:
  - Canned mussels and canned salmon (CIQUAL 10028 and 26119), 32% and 25% above ADEME. ADEME uses a canning step without the can, because the can is counted separately. The import falls back on ecoinvent's ordinary canning, which includes a tin, so the can is counted twice.
  - Three plant-based cheeses, 42 to 57% above.
  - Marshmallows, jelly candy, and hard candy and lollipops, 14 to 17% above. The other candies are within 5%.
  - Raspberry coulis, 12% above; a coconut-based drink and a spreadable dairy fat with 20% fat, 5% above.
  - Preserved duck, 11% below.
  - Three farmed shrimp and prawn foods, 10.5 to 11% below. Two other farmed shrimp foods are within 5%.
  - Seven coffee drinks and powders, and two chicory powders, 6 to 11% below.
  - Three coconut kernel foods, 5 to 7% below.
  - Cottonseed oil, 7% below, and persimmon, 5% below.

If you know the cause of an open point, [tell us](take-part.md#submit-evidence).

## Questions of method

ADEME's FAQ explains how it chooses the main packaging of each food. [ADEME's FAQ](https://doc.agribalyse.fr/documentation/nous-contactez/foire-aux-questions).

For comparisons of organic and conventional farming, van der Werf, Knudsen and Cederberg discuss how a comparison per kilogram can miss effects on soil and biodiversity. Their paper is about the method of comparison and can inform a proposed scenario. [Original research perspective](https://doi.org/10.1038/s41893-020-0489-6).

Results of 4.0 cannot be read as a trend against an earlier release without checking the background: 4.0 is built on ecoinvent 3.11, and ADEME changed recipes and packaging too. [ADEME's release history](https://doc.agribalyse.fr/documentation/nous-contactez/evolution-de-la-base-de-donnees).
