# Accessibility check

Checked against WCAG 2.2 AA in December 2026, on every page: finding a home and its estimate,
Ask the data, Read a listing, the scorecard and the privacy page.

## How

- **A checker script run in the browser** on each page: language set, one `main` and `h1`,
  heading levels in order, images with alt text, every box labelled, every button and link
  named, no duplicate ids, tables with captions and headers, and the contrast of every piece
  of visible text against what is behind it (4.5:1, or 3:1 for large text).
- **Keyboard only:** Tab through each page, checking the order, that everything can be
  reached and used, and what the focus looks like.
- **Narrow screens:** each page at 320 pixels wide, checking nothing needs sideways scrolling
  (tables and the map scroll inside their own boxes, as allowed).
- **Screen-reader behaviour, from the markup:** what is announced when results arrive or
  something fails.

The site already did most of this: the address search is a proper combobox driven by arrow
keys, the map and the sales table are named regions that can be focused and scrolled, the table
has a caption, errors use `role="alert"` and results `role="status"`, and all text passed the
contrast check.

**Now checked on every push.** The browser tests (`site/e2e`, `npm run e2e`) run axe against
WCAG 2.2 A and AA on the home page, an estimate, Ask the data, Read a listing and the scorecard,
and fail the build on anything it finds. They also find a home with the keyboard alone and check
that each page fits a phone's width. All passed when added (December 2026). axe catches roughly
a third to a half of problems, so the manual checks above still matter.

## What was fixed

| Problem | WCAG | Fix |
|---|---|---|
| The focus outline was amber on white, 1.8:1, too faint to see easily | 1.4.11, 2.4.7 | A dark ring inside the amber one (14:1) |
| On Ask the data and Read a listing, "Working it out…" was added to the page already filled in, which screen readers often don't announce, and nothing said when the answer arrived | 4.1.3 | A status line that is always on the page and changes its text, ending with "The answer is below" |
| Every page had the same title, "House prices" | 2.4.2 | Each page has its own ("Ask the data · House prices"), and an estimate's page is titled with its address |
| The listing box's character count wasn't tied to the box, and the 50-character minimum wasn't said | 1.3.1, 3.3.2 | The count describes the box (`aria-describedby`) and gives the minimum |

## Not covered

- Testing with real screen readers (NVDA, VoiceOver) and real users: the checks above are
  from the markup and the browser, not from listening to it.
- The map's markers can't be reached by keyboard; the same sales are all in the table next to
  it, so nothing is only on the map.
