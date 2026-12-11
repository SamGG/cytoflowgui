---
title: cytoflow
---

# cytoflow

cytoflow is a desktop application for flow, spectral and mass cytometry analyses. Each tool is a plugin:
you fill in its parameters, and it runs an R script that produces a report.

Everything happens in a **workspace**, a folder of your choice. Every run is recorded there as a **step**,
with its parameters, its log, its report and its output files. The output of a step can be the input of a
later one.

## Getting started

1. Download the Windows installer and the R ZIP from the
   [latest release](https://github.com/SamGG/cytoflowgui/releases/latest).
2. Start cytoflow; the setup wizard checks R, its packages and Pandoc.
3. Create or open a workspace.
4. Choose a tool in the menus, fill in the parameters and click **Run**.

More in [Detailed installation](installation.html).

## A typical analysis with a flowBunch

A flowBunch gathers a set of FCS files with the description of the files and of the channels.

1. [Create flowBunch](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_create.html) from a folder of FCS files.
2. [Edit its metadata](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_edit_metadata.html) and
   [validate the design](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_validate.html): batches, conditions, references.
3. [Adjust the transformations](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_transform.html).
4. [Design the sampling](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_design_sampling.html), then
   [export the cells](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_export_fcs.html).
5. Cluster the cells with your software of choice, then
   [import the results](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_import_analysis.html).
6. [Refine the clusters](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_refine_clusters.html),
   [extract their features](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_extract_features.html) or
   [split the cells into FCS files](https://samgg.github.io/cytoflowplugins/plugins/flowbunch_split.html).

## All plugins

Each tool has its own help page in the [list of plugins](https://samgg.github.io/cytoflowplugins/).

## Writing a plugin

A new tool is a folder with a small form and an R script: see [Writing a plugin](writing_a_plugin.html).
