# Helper of build_r_zip.ps1, run with the Rscript of the portable R that is being built.
#   Rscript build_r_library.R install <packages file> <cytoElements url> <name> <version>
#   Rscript build_r_library.R check   <packages file> <name> <version> <manifest file>
# <packages file> holds one "cran:<package>" or "bioc:<package>" per line.
# Everything goes into R's own library (.Library), as binaries only: the users have no Rtools.

args <- commandArgs(TRUE)
mode <- args[1]
spec <- readLines(args[2], warn = FALSE)
cran <- sub("^cran:", "", grep("^cran:", spec, value = TRUE))
bioc <- sub("^bioc:", "", grep("^bioc:", spec, value = TRUE))
wanted <- unique(c(cran, bioc))
lib <- .Library

if (mode == "install") {
  src_url <- args[3]
  options(
    repos = c(CRAN = "https://cloud.r-project.org"),
    pkgType = "binary", install.packages.compile.from.source = "never",
    Ncpus = 4L, timeout = 900
  )
  install.packages("BiocManager", lib = lib)
  options(repos = BiocManager::repositories())
  message("Bioconductor ", as.character(BiocManager::version()))
  todo <- setdiff(unique(c(wanted, "BiocManager", "remotes")), rownames(installed.packages(lib.loc = lib)))
  install.packages(todo, lib = lib)
  missing <- setdiff(wanted, rownames(installed.packages(lib.loc = lib)))
  if (length(missing) > 0L) stop("Not installed: ", paste(missing, collapse = ", "))
  # the package that is not on CRAN, from its release tag (dependencies as binaries)
  remotes::install_url(src_url, lib = lib, upgrade = "never")
  quit(status = 0L)
}

if (mode == "check") {
  src_name <- args[3]
  src_version <- args[4]
  manifest <- args[5]
  all <- unique(c(wanted, src_name, "BiocManager", "remotes", "rmarkdown", "jsonlite"))
  ok <- vapply(all, function(p) requireNamespace(p, quietly = TRUE), NA)
  if (!all(ok)) stop("Cannot load: ", paste(all[!ok], collapse = ", "))
  if (packageVersion(src_name) < src_version) {
    stop(src_name, " ", as.character(packageVersion(src_name)), " is older than ", src_version)
  }
  # the report engine: a real render, which needs Pandoc
  if (!rmarkdown::pandoc_available()) stop("Pandoc is not visible to R")
  rmd <- tempfile(fileext = ".Rmd")
  writeLines(c("---", "title: t", "---", "", "```{r}", "1 + 1", "```"), rmd)
  out <- rmarkdown::render(rmd, output_dir = tempdir(), quiet = TRUE)
  if (!file.exists(out)) stop("rmarkdown::render failed")
  # no package may come from a library outside the portable R (isolation)
  loaded <- vapply(all, function(p) dirname(find.package(p)), "")
  outside <- loaded[normalizePath(loaded, winslash = "/") != normalizePath(.Library, winslash = "/")]
  if (length(outside) > 0L) stop("Packages outside the portable library: ", paste(names(outside), collapse = ", "))
  info <- c(
    R.version.string,
    paste("Pandoc", as.character(rmarkdown::pandoc_version())),
    paste("Bioconductor", as.character(BiocManager::version())),
    "",
    "Packages of the plugins (name version):",
    paste(all, vapply(all, function(p) as.character(packageVersion(p)), ""))
  )
  writeLines(info, manifest)
  cat(info, sep = "\n")
  quit(status = 0L)
}

stop("mode must be install or check")
