# Storing the cells of a flowBunch (design note)

Status: implemented in cytoElements 0.2.0 (`R/fb_cells_store.R`, `R/fb_json.R`, `R/fb_io.R`); read in Python by
`cytoflowgui/services/fbstore.py`. Written 2026-12-11.

## Context

A flowBunch that holds its cells (`fb@exprs`: after *Import analysis results* or *Refine clusters*) saved
them only inside `<name>-flowBunch.rds`, which Python cannot read. Since cytoElements 0.2.0, `<name>-meta.json`
holds every other slot (typed JSON; the transformations are rebuilt from the panel), the xlsx is a copy to edit,
and the cells are `.npy` blocks (`cytoElements/R/fb_npy.R`). The RDS is no longer written; it stays readable for
old steps, whose folders are never modified (`cytoElements/tools/check_json_conversion.R` checks a workspace).

## What `exprs` holds

| Columns | Values | Type |
|---|---|---|
| Channels of the panel | intensities as drawn (compensated; transformed when `fb@options$transformed`) | double in R |
| `file_no` | number of the file in `pheno` | integer |
| `cell_no` | row of the event in its original FCS file, from 1 | integer |
| `<column>_no` | codes of pheno columns written by the export (`annotate`) | integer |
| Results of an analysis | DR coordinates, cluster codes (described in `procs$analysis`) | double / integer |

## Layout: blocks by origin, in the folder `<name>-cells/`

| File | Array | Type |
|---|---|---|
| `key.npy` | n x 2: `file_no`, `cell_no` (those present) | int32 |
| `analysis-<name>.npy` | n x 2 (DR, by axis) or n x 1 (clustering) | float32 / int32 (float32 when the codes are not whole) |
| `integers.npy` | the other integer columns | int32 |
| `channels.npy` | n x p, the other columns, column order | float32 (NaN for NA) |

- Every block is a 2-D array with the n rows of `key.npy`, in its order. `<name>-meta.json` (`cells`) lists the
  blocks with their file, dtype, shape, column names and R types, and MD5 (base R `tools::md5sum`: an integrity
  check, not security), plus the MD5 of `key.npy` that each block was aligned to; it also gives the class of
  `exprs` (data.frame, matrix, data.table), the order of all the columns and the derived codes. A changed, truncated
  or missing block, or one aligned to other cells, is refused on reading.
- Channels as one matrix: they don't change after the draw, so a single read is enough. In column order
  (as R holds a matrix), one channel is a contiguous slice for `numpy.load(..., mmap_mode="r")`.
- Adding a DR or a clustering adds one file; removing one deletes it. Nothing else is rewritten.
- A `<column>_no` code is not stored when it is exactly derivable: the dictionary links the column to that
  pheno column only (the name given by the export, so `patient_no` for a pheno column `patient_no`), pheno
  has `file_no`, and every cell holds the level of the value of its file. The json then lists it in `derived`
  with the code of each file (`file_no`, `codes`), and the column is rebuilt from `file_no` on reading, in R
  and in Python, at its place and with its type. Any other column is stored: a code that differs from the
  pheno of today (pheno edited after the export), a value without level, a channel that only looks like a
  code (`cluster_no` with no dictionary rows). The cells read back are always identical to those written.
- float32 for the intensities: most FCS files store float32 already, and the rounding of compensated or
  transformed values (relative 6e-8) is far below the measurement noise.
- Writing: everything is checked first (a value that cannot be saved stops before any file is written), then
  the xlsx, the blocks (each a temporary file then a rename), and `<name>-meta.json` last; blocks it does not
  list are then deleted. The names of the blocks are fixed, so a crash between the blocks and the json, in a
  folder written again, leaves blocks that do not match the previous json: reading refuses them rather than
  mixing two versions. Step folders are new for each run, so this concerns only a folder written twice.
- Sizes: 10^6 cells x 40 channels = 160 MB on disk (float32), 320 MB in R memory (double).

## Limits concerning `cell_no`

`cell_no` identifies a cell together with `file_no`. The import of an analysis matches the cells returned
by another software on this pair, so it must stay exact at every step it goes through.

| Where | Type | `cell_no` exact up to | Today |
|---|---|---|---|
| FCS file written by the export, read back by the import | float32 (all channels of an FCS file) | 2^24 = 16,777,216 | the export stops beyond (`fb_export_fcs.R`) |
| `.cell_key()` (`fb_import_analysis.R`) | double: `file_no * 2^25 + cell_no` | 2^25 - 1, while the key stays below 2^53 | assumes the FCS limit |
| R integer | int32 | 2^31 - 1 = 2,147,483,647 | |
| `key.npy` | int32 | 2^31 - 1 | |

So the storage is not the limit: **FCS exchange is.** A cell beyond row 16,777,216 of its
original file cannot be exported. Most files hold far fewer events, but a long spectral or mass acquisition
in one file can reach that size.

Ways to lift the limit if it is ever reached:

1. **Number the exported cells, not the original rows** (recommended). The export writes, per file, the rank of
   the cell among those drawn (1..count drawn), which stays small. `key.npy` keeps the map from rank to the
   original `cell_no`. The FCS keeps float32, and other software sees nothing new. Changes:
   `fb_export_fcs` and `fb_import_analysis`.
2. Split `cell_no` into two channels (`cell_no %/% 2^24` and `cell_no %% 2^24`). Simple, but other software
   sees two technical channels, and the user must keep both.
3. Write FCS in double (`$DATATYPE D`): exact to 2^53, but support varies across programs, and the file size
   doubles.

If the FCS limit is lifted, `.cell_key()` must change too: for instance `file_no * 2^31 + cell_no`, exact for
`file_no` below 2^22.

## Other limits

- **Rows:** an R data.frame or vector has at most 2^31 - 1 elements per column, far above any sample.
- **`readBin`:** reads at most 2^31 - 1 values per call. A `channels.npy` above that (5 x 10^7 cells x 40
  channels) has to be read in chunks of columns, which `.npy_read` does not do yet.
- **`file_no`:** int32, no practical limit.

## Decisions (2026-12-11)

1. **Blocks by origin** (`key`, `channels`, one block per analysis), not one file per channel.
2. **The `<column>_no` codes are derived when exact**, with the code of each file in the json, and restored
   on reading; otherwise they are stored like any other column.
3. **The FCS limit of `cell_no` stays an explicit stop** for now. Option 1 is the way to lift it when a file
   reaches it.
