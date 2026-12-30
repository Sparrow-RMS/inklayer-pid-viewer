# Issue log

Every problem met while building and running the pipeline, and where the fix belongs. No fix names a drawing, tag or
position; distances are in text heights of the sheet. Each fix was rerun on all four examples.

Runs: A = DG-004 (lines and text), B = DG-010 (picture only), E = a client's screenshot of a waste gas sheet with worksheets written for the test, C = test sheet with PDF comments, D = test sheet, turned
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
| 30 | E | A screenshot on a large empty page was not seen as a picture | The picture had to fill half the page | A page with no text and a picture is a picture | code |
| 31 | E, scan of A | Markings that are part of a picture could not be read | Only drawn colours were read | Coloured strokes are taken from the pixels; the scan of A now gives all five nodes | code |
| 32 | E | Six-pixel lettering: 2 to 4 of 23 tags read | Too small for any text reader | A model reads enlarged tiles; code refuses text where there is no lettering | code, prompt |
| 33 | E | Node label in another colour than its marking | Colours had to match | One label and one marking on a page belong together | code |
| 34 | E | A revision cloud touching the paint pulled four tags into the node | Touching shapes were one shape | Thin lines are cut off thick ones | code |
| 35 | E | Metric pipe numbers and `T-9xx-C` tags not understood | Only inch sizes and `P-9xxA` were known | Both forms added | code |
| 36 | E | A risk number that does not match its ratings was not noticed | No such check | Checked against the worksheet's own pattern, for any matrix | code |
| 37 | B | Matching colours by hue merged two nodes | Hue was used even where the exact colour matched | The exact colour wins; hue is the fallback. The total hid this: compare nodes, not only counts | code |
| 38 | all | The server could read a half-written log | The log was written in place | Files are swapped in whole | code |
| 39 | all | Findings about things that are not on the uploaded drawing, or wrong on it, stayed in the report | The judge saw code findings only as text and could not remove any | The second look checks them on crops; a clear "wrong" or "not on this drawing" sets one aside with its reason | code, prompt |
| 40 | all | Only the first of several unclear places, or of several marking gaps, was listed | Findings with one title and node shared an id | The id includes the place | code |
| 41 | all | A finding could show a tag in a title strip instead of in its node | The first printing was used | The printing that is in the node is shown | code |
| 42 | all | On Windows a review could fail to load or to rerun | A file was being read while it was swapped or removed | Both are tried again | code |
| 43 | all | A rerun in one folder could send another drawing's pictures to the judge | Old pictures were left in the folder | They are removed first | code |
| 44 | all | A line break in the workbook could start another question for the second look | Client text went in as written | Each line of a question is closed up | code |
| 45 | all | A judged finding quoting a marked node's rows could be set aside | Only the one node it names was looked at | It stays if a row it quotes belongs to a node that stays | code |
| 46 | D | A node that cites the uploaded drawing but is not marked could be set aside | The judge was asked about every unmarked node | One that cites this drawing always stays | code |
| 47 | all | A finding that only quoted a cell containing the expected words counted as a hit, and "rated" also matched "operated" | The answer key was loose patterns over a finding's whole text | A key names the check that fired, and nodes, tags, cells and words of the finding's own text; "can't verify" and set aside do not count | code |
| 48 | all | A measurement counted a run in which the model had failed to read the drawing or to answer part of the second look; a key missed a tag in quotes and a judged "Node 1"; a misspelled check, group, cell or pattern in a key was accepted | The server goes on after those failures; the tag reader takes a quote for an inch mark; the key was checked for field names only | `measure` marks such a run invalid; the scorer reads tags without their quotes and normalises the node; a key with an unusable value stops | code |
| 49 | pictures | Tesseract read none of the labels of a coloured picture drawing, so tags there could not be checked, and a single reader's misreading could be reported as incorrect | The text reader can't read small lettering under paint; one reading was taken as the truth | RapidOCR reads the picture in a sandbox and the model reads it too: either one means printed, only both mean certain | code |
| 50 | pictures | In review of the sandbox reading: the pages sent could grow to a hundred times the file and showed hidden layers and covered text; only the largest picture of a page was read; a citation without hyphens was called another drawing; a doubtful node label supported incorrect findings; a misreading by the model could lose the run; a timeout lost every page | The pages were copied as PDF objects; keys were compared only for codes of three parts; labels and nodes were not carried into every check; nothing was saved until the end | One flat picture of each page is sent; every large picture is read; cited numbers are matched in parts; doubtful nodes and unread pages give "can't verify"; the first result is kept; finished pages are used | code |
| 51 | all | The second look confirmed that drawn items were absent | They were too small to see in the wide picture sent | Enlarged close-ups of each spot go with the question, and the look may not confirm an absence it cannot see | code, prompt |
| 52 | all | A finding about a tag not on the drawing was set aside because a different tag was read there | Any reason was accepted with "wrong" | The look lists the cited tags it read, and without them the finding stays | code, prompt |
| 53 | pictures | Node labels made of instrument numbers marked a logo as two nodes | The text reader read only the number of a tag the AI read whole, and a small red patch matched it by hue | The text reader's word names no node where the model read a longer code or another label; only long paint matches by hue | code |
| 54 | pictures | One reader's misreading of a tag became a claim that it is never studied or never mentioned | Only the model's reading was kept where the two differed | Both are kept: the other one can withhold a claim, and the judge is told where they differ | code, prompt |
| 55 | pictures | The judge did not know which alarms are drawn at an instrument | A lone letter is no tag, so it was not passed on | Alarm letters beside an instrument are listed for it | code, prompt |
| 56 | all | A wrong drawing number passed beside a right one; two wrong numbers of one node gave one finding; a cell of a row was not checked | The field was compared as one text, and rows were not read | Each number is judged by itself, in every row too; beside a right one it is "can't verify" unless it is a slip for a printed one | code |
| 57 | all | The second look could set aside a finding it had not disproved: a corrected drawing number, a pipe number holding a tag's letters; a shortened metric line number was looked for as a tag | Any part of a reading counted | The cited number or tag itself must be read; the start of a line number written in full is that line | code, prompt |
| 58 | all | A safeguard of the failed item's loop was reported as incorrect, though it may not depend on it | Code decided from the tag letters, which mean different things on different drawings | Code claims only the very item that failed. A safeguard of the same loop number is "can't verify" until the second look, shown the drawing, every item read and its notes, says whether it depends on it | code, prompt |
| 59 | all | Unlike deviations were reported as studied twice | Guide words and filler words made them alike | Only the words that name things are compared, and different names or numbers mean different rows | code |
| 60 | pictures | A large set of pictures could not be sent to the sandbox, or timed out on the way | Lossless only; the upload had 60 seconds | Too large a set goes as JPEG; the upload has 300 seconds | code |
| 61 | pictures | A small title block beside the drawing was never read, and nothing said so | Only pictures a quarter of the largest were shown | From a fiftieth they are read; what is smaller is named in the report | code |
| 62 | all | In review: a safeguard naming the failed item beside another of its loop was no longer claimed; one question was asked per cell, without limit | Any other tag made it a loop candidate | The failed item itself is claimed whatever else is named; one question for each pair of failed item and safeguard, answering every finding of it, with a limit | code |
| 63 | all | In review: a short wrong drawing number beside a right one passed as checked; a vessel's tag, a year or a study number in a row was called a wrong drawing; a long cell or many rows took minutes | What could not be judged was dropped silently; any code with letters and digits counted | What has digits but can't be judged is named as not checked, cell by cell; tags and study numbers are no drawing numbers; each text is read once and no longer than a printed number | code |
| 64 | pictures | In review: a node label the AI read longer than the text reader did gave a false "not marked"; a doubt about a label without paint was lost; a picture outside the page widened the view | A whole label was skipped as a fragment; doubts were kept on nodes only; pictures were not clipped to the page | A fragment that reads as a label is kept as a doubt, for the page; pictures outside the page are ignored | code |
| 65 | all | A value read from a node's own sheet was cited on the cover, where that cell is empty | A node kept one sheet for all its cells | Each cell keeps its sheet | code |
| 66 | all | A paired tag or a pipe number in the drawing field counted as a drawing number, or as a wrong one; a node's bare number the AI read longer than the text reader did gave a false "not marked" | Only a single tag was excluded; a fragment was recorded only when written with "Node", and one digit was measured too small for its label box | Paired tags and pipe numbers are no drawing numbers and are named as not checked; a bare number in a label box is kept as a doubt | code |

## Baseline

Measured with `python -m hazop_agent.client_review.measure`. A change to what the pipeline reads stays only if it finds more or is wrong less often.

| Example | Code checks only | With the judging step |
|---|---|---|
| comments | 8 of 10 found, 10 findings | not measured: needs a live run |
| coloured_pipes | 6 of 7 found, 9 findings | not measured: needs a live run |

## Open

| Run | What still fails | Where the fix belongs |
|---|---|---|
| A | In a drawing-only run, a tank whose pipes are marked is listed as not in a node, with the nearest node beside it | code: follow the pipes to the vessel |
| A | Finds N11 but not N7 and TG-003 as studied but unmarked: they sit too close to other markings | code |
| B | LI-025, LI-026, two selector switches and all interlock diamonds are not read | code, or ask for a PDF with text |
| B | LT-026 is filed beside the nearest marking, not the tank it is connected to | code: follow the instrument's line |
| all | The code does not know which valve an interlock diamond acts on | code: follow signal lines |
| D as a picture | A picture of a page turned sideways: its labels are not read | code: turn the page upright first |
| E | The model that read the lettering was the one that built the test; not run with a live model on the server | process |
| all | Text copied between two causes is only noticed when it names equipment the cause does not involve | prompt: the judging step |
| all | The judging step has not been run by an independent model | process |
| pictures | A node's equipment list headed "Equipment and lines" is not read, so a line number written in full only there does not help with its short form. Reading it also adds "can't verify" tags | code: accept the label, then check what it brings |
| all | A drawing numbered like an equipment tag (letters and one number) is not taken from the workbook's citation, and a citation of that form is reported as not checked | code: tell the two apart by the title block |
| all | Whether the model can tell a dependent safeguard from an independent one has not been tried with a live model | process: a live run |
