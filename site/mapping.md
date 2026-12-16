# Mapping the inventory

A food inventory brings together ingredients, energy, transport and emissions. The import resolves each supplier input against the product and activity catalogues. For an emission, it looks for a flow in the appropriate environmental compartment so the impact method can characterize it.

In the [foreground catalogue](browse.md), try “peat”. An energy resource entering a process and an emission leaving it have different meanings. Check the direction, compartment, unit and method before choosing a characterization factor. A shared word in two flow names is insufficient evidence for assigning the same factor.

## What changed during linking

In the recorded build of 4.0, the import linked 178,906 of 180,279 supplier inputs at the matching stage, and converted the unit of 1,098 of them. It points 2,137 inputs straight at the ecoinvent dataset that ADEME's own mapping names. Of ADEME's 293 recipes for datasets it adapted from ecoinvent, the run rebuilt 237, deleted 49 empty shells and built 7 mixes. The final system keeps 500,438 exchanges, ecoinvent included, and drops 4,211. These counts come from different stages, so they do not add up to one another.

[Open the Link stage of the run](build.md#run-step-4).

## The mapping rules

- [`agribalyse-4.0-delete-aggregated-ecoinvent-processes.json`](../source/agribalyse-4.0-delete-aggregated-ecoinvent-processes.json) and [`agribalyse-4.0-delete-aggregated-ecoinvent-products.json`](../source/agribalyse-4.0-delete-aggregated-ecoinvent-products.json) take out the empty ecoinvent processes that the export names, and their products. Your own ecoinvent takes their place.
- [`agribalyse-4.0-ademe-technosphere-targets.json`](../source/randonneur_packages/agribalyse-4.0-ademe-technosphere-targets.json) links an input to the ecoinvent dataset that ADEME's mapping names for it.
- [`agribalyse-4.0-adapted-processes.json`](../source/agribalyse-4.0-adapted-processes.json) holds what ADEME changed in 293 adapted ecoinvent datasets: lines removed, suppliers exchanged and amounts of ADEME's own. It holds no ecoinvent amount. Nine more datasets cannot be rebuilt yet.
- [`agribalyse-4.0-ecoinvent-biosphere.json`](../source/agribalyse-4.0-ecoinvent-biosphere.json) and [`agribalyse-4.0-simapro-substance-renames.json`](../source/agribalyse-4.0-simapro-substance-renames.json) translate the names of SimaPro's elementary flows.
- [`agribalyse-4.0-extra-unit-conversions.json`](../source/agribalyse-4.0-extra-unit-conversions.json) holds unit conversions that inputs of AGRIBALYSE need and the general list does not have.
- [`agribalyse-4.0-curated-overrides.json`](../source/agribalyse-4.0-curated-overrides.json) holds hand-curated synonyms for elementary flows that link by no other rule.

A mapping can resolve an identifier while leaving a question about the product, geography or unit. [Inventory quality](../community/build-validation.md) describes how to examine that question in the finished inventory.
