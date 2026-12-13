---
title: A Field Guide to Neighborhood Tree Surveys
subtitle: A shared rendering reference for renderknecht
author:
  - Morgan Lee
  - Alex Rivera
date: "2026-10-15"
lang: en
pandoc-options:
  - toc
  - crossref
references:
  - id: survey-notes
    type: report
    title: Autumn Tree Survey Notes
    author:
      - family: Lee
        given: Morgan
    issued:
      date-parts:
        - [2026, 10, 15]
    publisher: Neighborhood Tree Survey Team
---

# Plan the survey

A tree survey records the location, species, and condition of each tree.
This sample guide uses the same Markdown to show how PDF and HTML display
titles, headings, lists, and other document features.

Start with a **street map** and mark the *survey boundary*. Use the
[OpenStreetMap website](https://www.openstreetmap.org/) to find street names.

## Choose a route

1. Mark the first and last stops on the map.
2. Walk one side of the street at a time.
3. Record each tree before you move to the next stop.

### Pack the field kit

- A printed map
- A tape measure
- A notebook and pencil

#### Mark the starting point

Write the street name and the nearest house number in your notebook.
Use a stable label such as `oak-street-01` for the first tree.

> Record what you can see. Leave uncertain details for a second visit.

# Record the observations

Use the same fields for each tree. Write `unknown` when you cannot
identify a species.[^species] The sample records come from the survey
notes [@survey-notes].

| Tree ID | Species | Trunk diameter (cm) | Condition |
| :------ | :------ | ------------------: | :-------- |
| OAK-01 | Red maple | 28 | Healthy |
| OAK-02 | Unknown | 19 | Needs a second visit |
| OAK-03 | White oak | 42 | Healthy |
| ELM-01 | American elm | 31 | Broken branch |
| ELM-02 | Red maple | 24 | Healthy |
| ELM-03 | White oak | 37 | Healthy |
| ELM-04 | Sugar maple | 22 | Healthy |
| ELM-05 | White oak | 43 | Needs a second visit |
| ELM-06 | American elm | 34 | Healthy |
| ASH-01 | Green ash | 18 | Broken branch |
| ASH-02 | Red maple | 33 | Healthy |
| ASH-03 | Unknown | 27 | Needs a second visit |
| ASH-04 | White oak | 52 | Healthy |
| ASH-05 | Green ash | 24 | Healthy |
| ASH-06 | Sugar maple | 21 | Healthy |
| PINE-01 | Eastern white pine | 36 | Healthy |
| PINE-02 | Eastern white pine | 48 | Broken branch |
| PINE-03 | Red maple | 20 | Healthy |
| PINE-04 | White oak | 45 | Healthy |
| PINE-05 | Unknown | 16 | Needs a second visit |
| PINE-06 | Eastern white pine | 32 | Healthy |
| BIRCH-01 | River birch | 26 | Healthy |
| BIRCH-02 | River birch | 18 | Healthy |
| BIRCH-03 | Sugar maple | 39 | Needs a second visit |
| BIRCH-04 | Red maple | 23 | Healthy |
| BIRCH-05 | Unknown | 15 | Needs a second visit |
| BIRCH-06 | White oak | 58 | Healthy |
| MAPLE-01 | Sugar maple | 45 | Healthy |
| MAPLE-02 | Sugar maple | 51 | Broken branch |
| MAPLE-03 | White oak | 62 | Healthy |
| MAPLE-04 | Red maple | 37 | Healthy |
| MAPLE-05 | American elm | 29 | Healthy |
| MAPLE-06 | Unknown | 12 | Needs a second visit |

Table: Sample observations from six streets.

## Format a record

The example uses `None` for a missing measurement. The code displays
`unknown` for that value and keeps measured diameters in centimeters.

```python
def format_diameter(diameter_cm: int | None) -> str:
    """Format a field measurement for the survey report."""
    if diameter_cm is None:
        return "unknown"
    return f"{diameter_cm} cm"


review_note = "If the tree has no visible leaves or fruit, record the location and return during the next survey to identify it."
```

# Review the records

Compare the route map with the tree IDs before filing the report.
The workflow in @fig:survey-workflow shows where this review fits.

```graphviz [Tree survey workflow| #fig:survey-workflow]
digraph Survey {
    rankdir=LR;
    node [shape=box];
    plan [label="Plan the route"];
    record [label="Record each tree"];
    review [label="Review the records"];
    plan -> record -> review;
}
```

---

## Share the report

Send the completed report to the survey team. Keep the notes with the report
so the next team can compare observations from the same trees.

[^species]: Record a leaf shape or take a photo to help identify the tree later.
