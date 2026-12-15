---
title: Detailed installation
---

[&larr; cytoflowgui](./)

# Detailed installation

Find below the installation steps.


## Requirements

* Windows 11
* disk space: 2GB
* Access rights: you can install on any folder you have write access, e.g. `C:/cytoflow`, that is refered below as `<root>` folder
* download repository: 
[latest release](https://github.com/SamGG/cytoflowgui/releases/latest)


## 1. Install prepared R

* Download the ZIP file (e.g. `cytoflowgui-R-4.6.2-win-x64.zip`) containing the prepared installation of R with all required packages
* Extract the ZIP content in `<root>`, which ends up to `C:/cytoflow/R-4.6.2`
* It takes 3 minutes to complete

![Install R](images/install_r.gif)


## 2. Install cytoflowgui

* Download the setup program `cytoflowgui-0.15.0-setup.exe` and run it
* Windows complains because the application is unsigned; go ahead
* Accept the license
* Select/set the folder for installation `<root>\cytoflowgui`,which ends up to `C:/cytoflow/cytoflowgui`
* Ask to create a desktop icon
* It takes less than 1 minute

![Install Application](images/install_app.gif)


## 3. First start

* Launch the application: it opens no dialog and shows the first steps below (each one is ticked once done)
* Open `? / Check setup` => locate the R installation by selecting the `Rscript.exe` file, e.g. `C:/cytoflow/R-4.6.2/bin/Rscript.exe`
* Open `? / Check for updates`, then follow instructions
* Installation is finished
* Create a Workspace, close the Steps window if needed
* Plugins are now available and the analysis can start

![Install Application](images/first_start.gif)


## Updating

* Open `? / Check for updates`, then follow instructions


## Troubleshooting

* For common problems, raise an issue on Github
