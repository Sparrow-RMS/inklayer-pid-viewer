# Issue log

Every problem met while building and running the pipeline, and where the fix belongs. No fix names a drawing, tag or
position; distances are in text heights of the sheet. Each fix was rerun on all four examples.

Runs: A = DG-004 (lines and text), B = DG-010 (picture only), C = test sheet with PDF comments, D = test sheet, turned
page and coloured pipes. C and D have planted errors.

| # | Run | What went wrong | Cause | Fix | Where |
|---|---|---|---|---|---|
| 1 | A | Nozzles N16, N18A, N18B "not on the drawing" | Nozzle names are printed with their size | Nozzles are their own kind of tag | code |
| 2 | A | A black cover box was read as a marking | Any annotation counted | Opaque plain boxes are ignored | code |
| 3 | A | A normal pipe crossing was reported as a marking error; the first fix then lost a real one | Drafting breaks look like missing pipe | A gap counts only near the end of the drawn line | code |
| 4 | B | Two of six nodes not found | Filled shapes were not treated as areas | Filled shapes are areas | code |
| 5 | B | 21 separate "tag not found" findings | The picture was read poorly, and each miss was reported | Tiled reading at twice the sharpness; misses on a picture become one "can't verify" | code |
| 6 | B | Instrument bubbles not read | The reader treats a circle and its text as artwork | Second reading with everything larger than a letter removed | code |
| 7 | B | The second reading lost some pipe numbers | The surest reading won, even when shorter | Longer readings are preferred | code |
| 8 | B | A pipe number was lost | An inch mark was read as a degree sign | Both are accepted | code |
| 9 | B | Tanks assumed where a node only feeds one | Node intent and boundary were used | Only the node's name and equipment count, up to the word "to" | code |
| 10 | C | Each PDF comment counted twice; two false marking errors | PyMuPDF returns comments among the drawing's lines | A copy without comments is read for the lines | code |
| 11 | C | Outlines reported as running past the pipe | Outlines were treated like traced pipes | Closed outlines are skipped in that check | code |
| 12 | C | Drawing number compared with pipe numbers | Any three-part code was accepted | Pipe numbers are taken out first; one finding per number | code |
| 13 | D | Worksheet not read at all | Heading "Node, 1 - Name" not understood; the message blamed the table | Heading form added; message names the real reason | code |
| 14 | D | Sideways bubbles not paired | Letters were expected above numbers on the page | Pairing follows the reading direction | code |
| 15 | D | Risk shown as unrated | Column "Freq" not recognised | Added; a missing rating column is now "can't verify" | code |
| 16 | D | The same finding repeated for each node | Reported per node | One finding per tag or per workbook | code |
| 17 | D | Close-ups of a turned page showed the wrong place | The turn was applied twice | Fixed, with a test | code |
| 18 | B | The task offered extra crops with no way to ask for one | Prompt described something that did not exist | `crop` command added and described | prompt |
| 19 | B | The judge had no printed notes | Words from a picture are not lines | Words are joined into lines | code |
| 20 | B | The judge could not cite a tag the reader had missed | Evidence had to be in the tag list | The judge may give a position; the second look must confirm it | prompt |
| 21 | A | A close-up showed the wrong tank | The wording is printed at every tank | The place nearest the node's marking is used | code |
| 22 | B | A judged claim said one valve where there are two | Judge error | Caught by the second look and corrected | prompt |
| 23 | A | Score showed 22 of 22 | Two key patterns were too loose | Patterns tightened; the score is 21 | answer key |
| 24 | all | A drawing without a workbook could not be run | The workbook was required | Drawing-only run: lists the tags by node, compares and judges nothing | code |
| 25 | A | Tanks were read as pipe numbers | An area number in front of a tag looks like a pipe size | Without an inch mark, a pipe number needs a pipe class | code |
| 26 | A | Nozzles written with a hyphen were listed as equipment | Only names printed with a size were known | Letters the drawing uses for nozzles are nozzles | code |
| 27 | A | A manhole size was taken for a drawing number | Any three-part code was accepted | A code followed by an inch mark is a size | code |
| 28 | A | Text under the sender's cover box was read | A cover hides text but leaves it in the file | Covered text is left out, and the report says it is still in the PDF | input |
| 29 | all | The judging prompt told the model to run a command | It was written for someone working in the folder | That part is only in the task file, not in the API call | prompt |
| 30 | all | Polling a running review sometimes failed with a JSON error (seen on Windows) | The log was written in place while the status route read it | It is written beside and swapped in, and read as UTF-8 | code |

## Open

| Run | What still fails | Where the fix belongs |
|---|---|---|
| A | In a drawing-only run, a tank whose pipes are marked is listed as not in a node, with the nearest node beside it | code: follow the pipes to the vessel |
| A | Finds N11 but not N7 and TG-003 as studied but unmarked: they sit too close to other markings | code |
| B | LI-025, LI-026, two selector switches and all interlock diamonds are not read | code, or ask for a PDF with text |
| B | LT-026 is filed beside the nearest marking, not the tank it is connected to | code: follow the instrument's line |
| all | The code does not know which valve an interlock diamond acts on | code: follow signal lines |
| all | Markings inside a scanned picture cannot be read; the run stops | by design for now |
| all | The judging step has not been run by an independent model | process |
