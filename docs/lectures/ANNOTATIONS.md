# Annotations & Highlighting in HTML Lectures

## Making Text Annotatable

Place explanatory prose inside elements with `data-sst-block-id="..."` nested inside `[data-sst-section-id="..."]`:

```html
<section data-sst-section-id="sec-01-dijkstra">
  <h2>1. Dijkstra's Algorithm</h2>
  <article data-sst-block-id="blk-01-greedy-choice">
    <p>Dijkstra's algorithm greedily selects the unvisited vertex with minimum tentative distance.</p>
  </article>
</section>
```

Exclude controls, diagrams, and code playgrounds with `data-sst-no-annotate`:

```html
<div class="graph-controls" data-sst-no-annotate>
  <button type="button">Next Step</button>
</div>
```

## Styling Highlighted Passages

The bridge wraps restored highlights in `<mark class="sst-highlight" data-sst-annotation-id="..." data-sst-hl-color="yellow|blue|green|pink">`. Include CSS rules for all 4 colors (`yellow`, `blue`, `green`, `pink`) in `src/styles.css` as shown in both starter templates.

## Conservative Restoration

When a lecture is updated, `restoreHighlightsInRoot()` matches `selectedText` inside the original `data-sst-block-id` using `prefix` and `suffix` context. If an exact unambiguous match cannot be found, the bridge reports the annotation ID in `detachedIds` and never attaches it to unrelated text.
