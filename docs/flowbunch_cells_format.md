# Storing the cells of a flowBunch (design note)

Status: layout decided (see the end), not implemented. Written 2026-12-11.

## Context

A flowBunch that holds its cells (`fb@exprs`: after *Import analysis results* or *Refine clusters*) saves
them today only inside `<name>-flowBunch.rds`, which Python cannot read. The plan is to make
`<name>-meta.json` the truth for the tables and lists, with the xlsx as a copy to edit. The results of an
analysis go in `.npy` files (`cytoElements/R/fb_npy.R`). This note covers the rest of `exprs`. Once the cells
have a format, the RDS can stop being written; it stays readable for old steps, whose folders are never
modified.

## What `exprs` holds today

| Columns | Values | Type |
|---|---|---|
| Channels of the panel | intensities as drawn (compensated; transformed when `fb@options$transformed`) | double in R |
| `file_no` | number of the file in `pheno` | integer |
| `cell_no` | row of the event in its original FCS file, from 1 | integer |
| `<column>_no` | codes of pheno columns written by the export (`annotate`) | integer |
| Results of an analysis | DR coordinates, cluster codes (described in `procs$analysis`) | double / integer |

## Proposal: blocks by origin, in a `cells/` folder

| File | Array | Type | Written |
|---|---|---|---|
| `cells/key.npy` | n x 2: `file_no`, `cell_no` | int32 | once, when the cells are drawn or imported |
| `cells/channels.npy` | n x p, column order | float32 | once, same time |
| `cells/<analysis>.npy` | n x 2 (DR) or n (clustering) | float32 / int32 | one per analysis, added later |

- Every block has the n rows of `key.npy`, in its order. `<name>-meta.json` lists the blocks with their file,
  type, shape, column names and SHA-256, plus the SHA-256 of `key.npy` that each block was aligned to. A
  block from another sample, or a truncated one, is refused on reading.
- Channels as one matrix: they don't change after the draw, so a single read is enough. In column order
  (as R holds a matrix), one channel is a contiguous slice for `numpy.load(..., mmap_mode="r")`.
- Adding a DR or a clustering adds one file; removing one deletes it. Nothing else is rewritten.
- The `<column>_no` codes are derived from `file_no` and `pheno`, so they are not stored: they are written
  again when the cells are exported to FCS.
- float32 for the intensities: most FCS files store float32 already, and the rounding of compensated or
  transformed values (relative 6e-8) is far below the measurement noise.
- Writing: temporary file then rename (`.npy_write`), blocks first, `<name>-meta.json` last. A crash leaves
  the previous `meta.json`, which still names the previous blocks and their SHA-256.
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

So the storage proposed here is not the limit: **FCS exchange is.** A cell beyond row 16,777,216 of its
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
2. **The `<column>_no` codes are derived** from `file_no` and `pheno`, never stored; the export writes them.
3. **The FCS limit of `cell_no` stays an explicit stop** for now. Option 1 is the way to lift it when a file
   reaches it.
