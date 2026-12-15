![MathModDB Logo](https://images.portal.mardi4nfdi.de/images/8/8b/MathModDBLogo2.png)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.14887874.svg)](https://doi.org/10.5281/zenodo.14887874)

# MathModDB

MathModDB is a database of mathematical models developed by the Mathematical Research Data Initiative ([MaRDI](https://www.mardi4nfdi.de)). MathModDB defines a data model with classes (Mathematical Model, Mathematical Formulation, Academic Discipline, Research Problem, Quantity [Kind], Computational Task, Publication), object properties/relations, data properties and annotation properties as an ontology. This ontology is populated with individuals/data from various fields of applied mathematics, making it a knowledge graph.

For more detailed information on the ontology and the knowledge graph please refer to the [MathModDB page on the MaRDI portal](https://portal.mardi4nfdi.de/wiki/MathModDB). For a high level description and evolutionary history of MathModDB please refer to our papers listed in the [References](#References) subsection. 

This version is in OWL and automatically generated from the [MaRDI Portal](https://portal.mardi4nfdi.de/) version, which is always the most up-to-date version ans which is powered by Wikibase. This OWL version is always a more or less up-to-date snapshot of the portal data. Please always check the date of the release. Changes and additions to the dataset are made exclusively to the portal version, and are later reflected in the OWL version here as part of a regular update process (frequency to be confirmed).    

## Version and Release date

Version 2.0.0

Released on 2026-07-28


## Authors

* [Aurela Shehu](https://orcid.org/0000-0002-1994-0612), Weierstrass Institute Berlin for Applied Analysis and Stochastics
* [Björn Schembera](https://orcid.org/0000-0003-2860-6621), University of Stuttgart
* [Burkhard Schmidt](https://orcid.org/0000-0002-9658-499X), Weierstrass Institute Berlin for Applied Analysis and Stochastics
* [Christine Biedinger](https://orcid.org/0009-0002-5082-8386), Fraunhofer Institute for Industrial Mathematics ITWM
* [Jochen Fiedler](https://orcid.org/0000-0002-9176-780X), Fraunhofer Institute for Industrial Mathematics ITWM 
* [Marco Reidelbach](https://orcid.org/0000-0002-1919-1834), Zuse Institute Berlin 
* [Thomas Koprucki](https://orcid.org/0000-0001-6235-9412), Weierstrass Institute Berlin for Applied Analysis and Stochastics 

## Usage

The ontology and the data included is represented in OWL, serialized as RDF/XML in the two files in this repository. 

* `MathModDB.owl` is the version as designed by the MathModDB team members. This "lean" version includes, for example, only one direction of object property relations -- the other direction can be easily inferred automatically by a reasoner, if the inverses are defined.


These files can opened with Protégé or any other tool for that purpose.

A detailed description of the main concepts, classes and relations of the ontology as well as their individuals can be found on https://mardi4nfdi.github.io/MathModDB/. This documentation is created with Widoco. More high level descriptions can be found in the [References](#References) section.

An educational toy example where MathModDB is used to model falling apples (as described [here](https://link.springer.com/chapter/10.1007/978-3-031-81974-2_8#Sec9)) can be found on the branch [tutorial_material](https://github.com/MaRDI4NFDI/MathModDB/tree/tutorial_material), where the only individuals are those needed for the example.


## Citation

In case you are refering to or using MathModDB, please use the following citation:

`Shehu, A., Schembera, B., Schmidt, B., Biedinger, C., Fiedler, J., Reidelbach, M., & Koprucki, T. (2026). MathModDB - An Ontology and Knowledge Graph for Mathematical Models (Version v2.0.0). Zenodo. https://doi.org/10.5281/zenodo.22010129`


## References

Shehu, A., Schembera, B., Baum, R., Bailly, K. (2026). TS4MathModDB: When the OWL meets the Wikibase – Keeping two Worlds in Sync. Presentation at UC4B 2026 (TS4NFDI). Zenodo. <https://doi.org/10.5281/zenodo.24923231>

Schembera, B., Wübbeling, F., Kleikamp, H., Schmidt, B., Shehu, A., Reidelbach, M., Biedinger, C., Fiedler, J., Koprucki, T., Iglezakis, D. and Göddeke, D., (2025). Towards a Knowledge Graph for Models and Algorithms in Applied Mathematics. In Research Conference on Metadata and Semantics Research (pp. 95–109). Springer Nature. https://doi.org/10.1007/978-3-031-81974-2_8

Schembera, B., Wübbeling, F., Kleikamp, H., Biedinger, C., Fiedler, J., Reidelbach, M., Shehu, A., Schmidt, B., Koprucki, T., Iglezakis, D. and Göddeke, D., (2024). Ontologies for models and algorithms in applied mathematics and related disciplines. In Research Conference on Metadata and Semantics Research (pp. 161-168). Cham: Springer Nature Switzerland. https://doi.org/10.1007/978-3-031-65990-4_14 

Schembera, B., Wübbeling, F., Koprucki, T., Biedinger, C., Reidelbach, M., Schmidt, B., Göddeke, D. and Fiedler, J., (2023), September. Building Ontologies and Knowledge Graphs for Mathematics and its Applications. In Proceedings of the Conference on Research Data Infrastructure (Vol. 1). https://doi.org/10.52825/cordi.v1i.255

## Contact


## License

The ontology MathModDB is licensed under **[CC-BY 4.0](https://creativecommons.org/licenses/by/4.0/)**.


## Funding Acknowledgements
The work has been funded by the Deutsche Forschungsgemeinschaft (DFG, German Research Foundation), under the National Research Data Infrastructure - NFDI 29/1 and NFDI 29/2 - project number 460135501, “MaRDI – Mathematische Forschungsdateninitiative”. 

<p align="center">
<img width="35%" height="35%" alt="MaRDI_Logo_L_3_rgba" src="https://github.com/user-attachments/assets/9852f4fe-0ee9-4085-927e-cc48b6b4625b" />
</p>
