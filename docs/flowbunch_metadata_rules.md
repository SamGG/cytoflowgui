# flowBunch compliance and metadata editing rules

The cytoflow plugin *Edit flowBunch metadata* writes a flowBunch only if the edited metadata leaves it consistent.
The rules come from `fb_meta_restore()` and `fb_check_consistency()` in cytoElements 0.1.4. *Annotate flowBunch
pheno (files)* applies the same ones. The experimental design (batches, conditions, references) is not checked.

| Outcome | Meaning |
| --- | --- |
| Accepted | The edit is kept and listed in the report |
| Restored | The value is taken back from the input flowBunch, with a warning |
| Refused | An error: no flowBunch is written |

A column can only be restored if the input flowBunch had it.

## Compliance rules of a flowBunch

A flowBunch is compliant when none of these checks fails. Each failure is an error, except C4, which is a warning.

| # | Part | Rule |
| --- | --- | --- |
| C1 | pheno | There is at least one file |
| C2 | pheno | `file_name` and `sample_id` exist and have no blank cell |
| C3 | pheno | `file_name` is unique |
| C4 | pheno | `sample_id` is unique (warning) |
| C5 | pheno | `file_no`, if present, holds unique whole numbers of at least 1; gaps are allowed |
| C6 | panel | There is at least one channel; `fcs_colname` and `antigen` exist; `fcs_colname` is filled and unique |
| C7 | transformation | `transf_method` and `transf_params` are both present or both absent |
| C8 | transformation | Each method is known (`none`, `asinh`); an `asinh` cofactor is above 0; an offset is a finite number |
| C9 | transformation | The stored functions match the panel: none missing, none left over |
| C10 | FCS files | Every file of pheno is found on disk |
| C11 | cells | If cells are stored, `file_no` exists in them and in pheno, and every cell belongs to a file of pheno |
| C12 | cells | Every channel of the cells is in the panel |

The FCS files are only looked for, not opened: their channels and event counts are not checked.

## Rules checked by Edit flowBunch metadata

The edited file is compared with the input flowBunch. Files are matched by `file_name`, channels by `fcs_colname`.

### Pheno

| Edit | Outcome |
| --- | --- |
| `file_name` column removed | Refused |
| File added, renamed or listed twice | Refused |
| Row removed, no cells stored | Accepted with a warning: the file is left out of further analysis |
| Row removed, cells stored | Refused |
| `sample_id` column removed or cell blanked | Restored |
| `file_no` column removed, or value changed or blanked | Restored |
| Rows sorted | Accepted |
| Any other column added or removed, or value changed | Accepted |

### Panel

| Edit | Outcome |
| --- | --- |
| `fcs_colname` column removed | Refused |
| Channel added, renamed or listed twice | Refused |
| Channel row removed | Restored after the channel that preceded it |
| `antigen` column removed or cell blanked | Restored |
| Any other column added or removed, or value changed | Accepted |

### Transformation

| Edit | Outcome |
| --- | --- |
| `transf_method`, `transf_params` or `transf_offset` column removed | Restored |
| Display limit column removed (`x_min`, `x_max`, `c_min`, `c_max`) | Restored |
| `transf_params` blanked while the method is unchanged and needs it | Restored |
| `transf_method` blanked or set to `none` | Accepted |
| `transf_offset` or a display limit blanked | Accepted: default offset, or no limit |
| Unknown method, invalid cofactor or offset | Refused |
| Method, cofactor or offset changed while the stored cells are already transformed | Restored; a newly added transformation column is dropped |

Display limits stay editable with transformed cells, because they do not alter intensities.

### FCS files

| Edit or situation | Outcome |
| --- | --- |
| `TOT`, `acq_datetime` or `acq_date` removed or changed | Restored |
| `PAR`, `DATE`, `BTIM` or `ETIM` removed | Accepted |
| `PAR`, `DATE`, `BTIM` or `ETIM` changed | Restored |
| `file_name` changed to another path | Refused, as a renamed file |
| A file cannot be found on disk | Refused |

### Other

| Situation | Outcome |
| --- | --- |
| Metadata file missing or unreadable, or both `pheno` and `panel` sheets missing | Refused |
| One of the two sheets missing | Restored |
| Extra sheets | Ignored |
| Options, history and stored cells | Taken from the input flowBunch and kept |

## What happens on Run

1. Read the input flowBunch and the metadata file.
2. Apply the edit rules and restore values.
3. Check compliance (rules C1 to C12).
4. If there is no error, write the flowBunch into the step `data/` folder. Otherwise nothing is written.

If files or channels cannot be matched, the compliance rules are not checked: the matching errors come first.

- The metadata file is the draft or edited copy you chose; if left empty, the one in the flowBunch folder.
- The step ends with status *ok* even when nothing is written, so read the verdict in the report.
- The report groups errors and restored values under pheno, panel, transformation, FCS files and other.
- It also lists the accepted changes, showing at most 200 changed cells per table.
