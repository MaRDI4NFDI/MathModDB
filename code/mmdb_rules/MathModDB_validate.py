#!/usr/bin/env python3
"""
MathModDB_validate.py

Runs the MathModDB "violation" SPARQL queries (Academic Discipline, Research
Problem, Mathematical Model, Formula, Computational Task, Quantity, Quantity
Kind) against the MaRDI query service and reports only the violations found.
A category with zero violations is reported as clean, not listed in detail.

Usage:
    python3 MathModDB_validate.py [--csv out.csv] [--endpoint URL] [--timeout SECONDS]

    py MathModDB_validate.py            (Windows, if "python3" isn't recognized)

By default a plain-text report is printed to the console. Pass --csv to also
write every violation row (query, violationType, item, relatedValue, detail)
to a CSV file, which is handy for tracking violations over time or opening
in a spreadsheet.

No third-party packages required -- only the Python standard library.
"""

import argparse
import csv
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_ENDPOINT = "https://query.portal.mardi4nfdi.de/sparql"
DEFAULT_TIMEOUT = 60

QUERIES = [
    (
        "Academic Discipline",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `contains` (P1560) value is not a MathModDB research problem
    ?item wdt:P31 wd:Q60231 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt .
    ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q6534292 .
    }
    BIND("contains-wrong-type" AS ?violationType)
    BIND("contains value is not an instance of research problem" AS ?detail)
  }
  UNION
  {
    # 2. `specialized by` (P1684) value is not an academic discipline (community not required)
    ?item wdt:P31 wd:Q60231 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt .
    ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q60231 .
    }
    BIND("specializedBy-wrong-type" AS ?violationType)
    BIND("specialized-by value is not an instance of academic discipline" AS ?detail)
  }
  UNION
  {
    # 3. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q60231 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 4. `described by source` role qualifier (pq:P560) not in the allowed set
    ?item wdt:P31 wd:Q60231 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue ;
          pq:P560 ?role .
    FILTER (?role NOT IN (
      wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349,
      wd:Q6775621, wd:Q6825292, wd:Q6825298
    ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Research Problem",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `modelled by` (P1513) value is not a mathematical model (community not required)
    ?item wdt:P31 wd:Q6534292 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item wdt:P1513 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q68663 .
    }
    BIND("modelledBy-wrongType" AS ?violationType)
    BIND("modelled-by value is not an instance of mathematical model" AS ?detail)
  }
  UNION
  {
    # 2. `specialized by` (P1684) value is not a research problem (community not required)
    ?item wdt:P31 wd:Q6534292 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt .
    ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q6534292 .
    }
    BIND("specializedBy-wrongType" AS ?violationType)
    BIND("specialized-by value is not an instance of research problem in community MathModDB" AS ?detail)
  }
  UNION
  {
    # 3. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q6534292 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 4. `described by source` role qualifier (pq:P560) not in the allowed set
    ?item wdt:P31 wd:Q6534292 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue ;
          pq:P560 ?role .
    FILTER (?role NOT IN (
      wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349,
      wd:Q6775621, wd:Q6825292, wd:Q6825298
    ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Mathematical Model",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `assumes` (P1674) value is not a formula
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item wdt:P1674 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q96183 .
    }
    BIND("assumes-wrongType" AS ?violationType)
    BIND("assumes value is not an instance of formula" AS ?detail)
  }
  UNION
  {
    # 2. `contains` (P1560) value is neither a mathematical model nor a formula
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt .
    ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q68663 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q96183 . }
    }
    BIND("contains-wrongType" AS ?violationType)
    BIND("contains value is neither an instance of mathematical model nor formula" AS ?detail)
  }
  UNION
  {
    # 3. `contains` (P1560) role qualifier (pq:P560) invalid, when the value is a formula
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt .
    ?stmt ps:P1560 ?relatedValue ;
          pq:P560 ?role .
    ?relatedValue wdt:P31 wd:Q96183 .
    FILTER (?role NOT IN (
      wd:Q6775641, wd:Q6534259, wd:Q6775579, wd:Q6775587,
      wd:Q6534262, wd:Q6534266, wd:Q6534267, wd:Q6534264,
      wd:Q6480299, wd:Q6480317, wd:Q6480341, wd:Q6534255,
      wd:Q6480295, wd:Q7270342, wd:Q6775640, wd:Q6775618
    ))
    BIND("contains-invalidRole" AS ?violationType)
    BIND(CONCAT("contains (formula-valued) role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 4. `approximated by` (P1655) value is not a mathematical model
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1655 ?stmt .
    ?stmt ps:P1655 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q68663 .
    }
    BIND("approximatedBy-wrongType" AS ?violationType)
    BIND("approximated-by value is not an instance of mathematical model" AS ?detail)
  }
  UNION
  {
    # 5. `discretized by` (P1656) value is not a mathematical model
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1656 ?stmt .
    ?stmt ps:P1656 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q68663 .
    }
    BIND("discretizedBy-wrongType" AS ?violationType)
    BIND("discretized-by value is not an instance of mathematical model" AS ?detail)
  }
  UNION
  {
    # 6. `linearized by` (P1657) value is not a mathematical model
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1657 ?stmt .
    ?stmt ps:P1657 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q68663 .
    }
    BIND("linearizedBy-wrongType" AS ?violationType)
    BIND("linearized-by value is not an instance of mathematical model" AS ?detail)
  }
  UNION
  {
    # 7. `specialized by` (P1684) value is not a MathModDB mathematical model
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt .
    ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q68663 .
      ?relatedValue wdt:P1495 wd:Q6534265 .
    }
    BIND("specializedBy-wrongType" AS ?violationType)
    BIND("specialized-by value is not an instance of mathematical model in community MathModDB" AS ?detail)
  }
  UNION
  {
    # 8. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 9. `described by source` role qualifier (pq:P560) not in the allowed set
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue ;
          pq:P560 ?role .
    FILTER (?role NOT IN (
      wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349,
      wd:Q6775621, wd:Q6825292, wd:Q6825298
    ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 10. `used by` (P147) value is not a computational task
    ?item wdt:P31 wd:Q68663 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P147 ?stmt .
    ?stmt ps:P147 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q6534247 .
    }
    BIND("usedBy-wrongType" AS ?violationType)
    BIND("used-by value is not an instance of computational task in community MathModDB" AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Formula",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `assumes` (P1674) value is not a formula (narrow type: Q96183 only)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item wdt:P1674 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 wd:Q96183 .
    }
    BIND("assumes-wrongType" AS ?violationType)
    BIND("assumes value is not an instance of formula" AS ?detail)
  }
  UNION
  {
    # 2. `approximated by` (P1655) value is not a formula (or formula subtype)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1655 ?stmt .
    ?stmt ps:P1655 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?ft .
      VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    }
    BIND("approximatedBy-wrongType" AS ?violationType)
    BIND("approximated-by value is not an instance of formula (or subtype)" AS ?detail)
  }
  UNION
  {
    # 3. `contains` (P1560) value is neither a formula/subtype nor a quantity
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt .
    ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 ?ft . VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 } .  }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534237 . }
    }
    BIND("contains-wrongType" AS ?violationType)
    BIND("contains value is neither an instance of formula (or subtype) nor quantity" AS ?detail)
  }
  UNION
  {
    # 4. `contains` (P1560) role qualifier (pq:P560) invalid, when the value is a formula/subtype
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt .
    ?stmt ps:P1560 ?relatedValue ;
          pq:P560 ?role .
    ?relatedValue wdt:P31 ?ft .
    VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    FILTER (?role NOT IN (
      wd:Q6775641, wd:Q6534259, wd:Q6775579, wd:Q6775587,
      wd:Q6534262, wd:Q6534266, wd:Q6534267, wd:Q6534264,
      wd:Q6775588, wd:Q6775640, wd:Q6775618
    ))
    BIND("contains-invalidRole" AS ?violationType)
    BIND(CONCAT("contains (formula-valued) role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 5. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 6. `described by source` role qualifier (pq:P560) not in the allowed set
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt .
    ?stmt ps:P286 ?relatedValue ;
          pq:P560 ?role .
    FILTER (?role NOT IN (
      wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349,
      wd:Q6775621, wd:Q6825292, wd:Q6825298
    ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 7. `discretized by` (P1656) value is not a formula (or subtype)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1656 ?stmt .
    ?stmt ps:P1656 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?ft .
      VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    }
    BIND("discretizedBy-wrongType" AS ?violationType)
    BIND("discretized-by value is not an instance of formula (or subtype)" AS ?detail)
  }
  UNION
  {
    # 8. `linearized by` (P1657) value is not a formula (or subtype)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1657 ?stmt .
    ?stmt ps:P1657 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?ft .
      VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    }
    BIND("linearizedBy-wrongType" AS ?violationType)
    BIND("linearized-by value is not an instance of formula (or subtype)" AS ?detail)
  }
  UNION
  {
    # 9. `nondimensionalized by` (P1658) value is not a formula (or subtype)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1658 ?stmt .
    ?stmt ps:P1658 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?ft .
      VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    }
    BIND("nondimensionalizedBy-wrongType" AS ?violationType)
    BIND("nondimensionalized-by value is not an instance of formula (or subtype)" AS ?detail)
  }
  UNION
  {
    # 10. `specialized by` (P1684) value is not a formula (or subtype)
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt .
    ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?ft .
      VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    }
    BIND("specializedBy-wrongType" AS ?violationType)
    BIND("specialized-by value is not an instance of formula (or subtype)" AS ?detail)
  }
  UNION
  {
    # 11. `has defining formula` (P989) statement value is not a literal
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P989 ?stmt .
    ?stmt ps:P989 ?relatedValue .
    FILTER (!isLiteral(?relatedValue))
    BIND("hasDefiningFormula-notLiteral" AS ?violationType)
    BIND("has-defining-formula value is not a literal" AS ?detail)
  }
  UNION
  {
    # 12. `is in defining formula` (P983) statement value is not a literal
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    ?item p:P983 ?stmt .
    ?stmt ps:P983 ?relatedValue .
    FILTER (!isLiteral(?relatedValue))
    BIND("isInDefiningFormula-notLiteral" AS ?violationType)
    BIND("is-in-defining-formula value is not a literal" AS ?detail)
  }
  UNION
  {
    # 13. `has defining formula` (P989) and `is in defining formula` (P983) must be both present or both absent
    ?item wdt:P31 wd:Q96183 .
    ?item wdt:P1495 wd:Q6534265 .
    {
      ?item p:P989 ?s1 .
      FILTER NOT EXISTS { ?item p:P983 ?s2 }
    }
    UNION
    {
      ?item p:P983 ?s2 .
      FILTER NOT EXISTS { ?item p:P989 ?s1 }
    }
    BIND("definingFormula-coOccurrence" AS ?violationType)
    BIND("has-defining-formula and is-in-defining-formula must both be present or both absent" AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Computational Task",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `assumes` (P1674) value is not a formula
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item wdt:P1674 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q96183 .}
    BIND("assumes-wrongType" AS ?violationType)
    BIND("assumes value is not an instance of formula" AS ?detail)
  }
  UNION
  {
    # 2. `approximated by` (P1655) value is not a computational task
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1655 ?stmt . ?stmt ps:P1655 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534247 . }
    BIND("approximatedBy-wrongType" AS ?violationType)
    BIND("approximated-by value is not an instance of computational task" AS ?detail)
  }
  UNION
  {
    # 3. `contains` (P1560) value is none of: computational task, formula/subtype, quantity, quantity kind
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534247 . }
      UNION
      { ?relatedValue wdt:P31 ?ft . VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 } . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("contains-wrongType" AS ?violationType)
    BIND("contains value is not a MathModDB computational task, formula, quantity, or quantity kind" AS ?detail)
  }
  UNION
  {
    # 4. `contains` role qualifier invalid, when the value is a formula/subtype
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P560 ?role .
    ?relatedValue wdt:P31 ?ft . VALUES ?ft { wd:Q96183 wd:Q6672081 wd:Q6822213 wd:Q6672083 }
    FILTER (?role NOT IN (
      wd:Q6775641, wd:Q6534259, wd:Q6775579, wd:Q6775587, wd:Q6534262, wd:Q6534266, wd:Q6534267, wd:Q6534264,
      wd:Q6480299, wd:Q6480317, wd:Q6480341, wd:Q6534255, wd:Q6480295, wd:Q7270342, wd:Q6775640, wd:Q6775618
    ))
    BIND("contains-invalidRole-formula" AS ?violationType)
    BIND(CONCAT("contains (formula-valued) role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 5. `contains` role qualifier invalid, when the value is a quantity
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P560 ?role .
    ?relatedValue wdt:P31 wd:Q6534237 .
    FILTER (?role NOT IN ( wd:Q6775641, wd:Q6480317, wd:Q6480299, wd:Q6534255, wd:Q6480295, wd:Q6480341 ))
    BIND("contains-invalidRole-quantity" AS ?violationType)
    BIND(CONCAT("contains (quantity-valued) role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 6. `contains` role qualifier invalid, when the value is a quantity kind
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P560 ?role .
    ?relatedValue wdt:P31 wd:Q6534245 .
    FILTER (?role NOT IN ( wd:Q6775641, wd:Q6480317, wd:Q6480299, wd:Q6534255, wd:Q6480295, wd:Q6480341 ))
    BIND("contains-invalidRole-quantityKind" AS ?violationType)
    BIND(CONCAT("contains (quantity-kind-valued) role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 7. `contains` order-number qualifier (pq:P1569) invalid, when the value is a computational task
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P1569 ?order .
    ?relatedValue wdt:P31 wd:Q6534247 .
    FILTER (?order NOT IN ("1","2","3","4","5","6","7","8","9","10"))
    BIND("contains-invalidOrderNumber" AS ?violationType)
    BIND(CONCAT("contains (computational-task-valued) order-number qualifier is not an allowed value: ", STR(?order)) AS ?detail)
  }
  UNION
  {
    # 8. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 9. `described by source` role qualifier not in the allowed set
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue ; pq:P560 ?role .
    FILTER (?role NOT IN ( wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349, wd:Q6775621, wd:Q6825292, wd:Q6825298 ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 10. `discretized by` (P1656) value is not a computational task
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1656 ?stmt . ?stmt ps:P1656 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534247 . }
    BIND("discretizedBy-wrongType" AS ?violationType)
    BIND("discretized-by value is not an instance of computational task" AS ?detail)
  }
  UNION
  {
    # 11. `linearized by` (P1657) value is not a computational task
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1657 ?stmt . ?stmt ps:P1657 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534247 . }
    BIND("linearizedBy-wrongType" AS ?violationType)
    BIND("linearized-by value is not an instance of computational task" AS ?detail)
  }
  UNION
  {
    # 12. `specialized by` (P1684) value is not a computational task
    ?item wdt:P31 wd:Q6534247 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt . ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534247 . }
    BIND("specializedBy-wrongType" AS ?violationType)
    BIND("specialized-by value is not an instance of computational task" AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Quantity",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `approximated by` (P1655) value is not a quantity
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1655 ?stmt . ?stmt ps:P1655 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534237 . }
    BIND("approximatedBy-wrongType" AS ?violationType)
    BIND("approximated-by value is not an instance of quantity" AS ?detail)
  }
  UNION
  {
    # 2. `contains` (P1560) value is neither a quantity nor quantity kind
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("contains-wrongType" AS ?violationType)
    BIND("contains value is neither an instance of quantity nor quantity kind" AS ?detail)
  }
  UNION
  {
    # 3. `contains` role qualifier not in the allowed set
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P560 ?role .
    FILTER (?role NOT IN ( wd:Q6775641, wd:Q6480317, wd:Q6480299, wd:Q6534255, wd:Q6480295, wd:Q6480341 ))
    BIND("contains-invalidRole" AS ?violationType)
    BIND(CONCAT("contains role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 4. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 5. `described by source` role qualifier not in the allowed set
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue ; pq:P560 ?role .
    FILTER (?role NOT IN ( wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349, wd:Q6775621, wd:Q6825292, wd:Q6825298 ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 6. `linearized by` (P1657) value is not a quantity
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1657 ?stmt . ?stmt ps:P1657 ?relatedValue .
    FILTER NOT EXISTS { ?relatedValue wdt:P31 wd:Q6534237 . }
    BIND("linearizedBy-wrongType" AS ?violationType)
    BIND("linearized-by value is not an instance of quantity" AS ?detail)
  }
  UNION
  {
    # 7. `nondimensionalized by` (P1658) value is neither a quantity nor quantity kind
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1658 ?stmt . ?stmt ps:P1658 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("nondimensionalizedBy-wrongType" AS ?violationType)
    BIND("nondimensionalized-by value is neither an instance of quantity nor quantity kind" AS ?detail)
  }
  UNION
  {
    # 8. `specialized by` (P1684) value is neither a quantity nor quantity kind
    ?item wdt:P31 wd:Q6534237 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt . ?stmt ps:P1684 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("specializedBy-wrongType" AS ?violationType)
    BIND("specialized-by value is neither an instance of quantity nor quantity kind in community MathModDB" AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
    (
        "Quantity Kind",
        """
SELECT ?violationType ?item ?relatedValue ?detail
WHERE {
  {
    # 1. `contains` (P1560) value is neither a quantity nor a quantity kind
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("contains-wrongType" AS ?violationType)
    BIND("contains value is neither an instance of quantity nor quantity kind" AS ?detail)
  }
  UNION
  {
    # 2. `contains` role qualifier not in the allowed set
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1560 ?stmt . ?stmt ps:P1560 ?relatedValue ; pq:P560 ?role .
    FILTER (?role NOT IN ( wd:Q6775641, wd:Q6480317, wd:Q6480299, wd:Q6534255, wd:Q6480295, wd:Q6480341 ))
    BIND("contains-invalidRole" AS ?violationType)
    BIND(CONCAT("contains role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 3. `described by source` (P286) value is not an allowed publication type
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue .
    FILTER NOT EXISTS {
      ?relatedValue wdt:P31 ?type .
      VALUES ?type {
        wd:Q56887 wd:Q56888 wd:Q56552 wd:Q56763  wd:Q57010 wd:Q56927
        wd:Q56401 wd:Q57006 wd:Q56973 wd:Q56536 wd:Q7268923 wd:Q7270076
        wd:Q56538 wd:Q56449 wd:Q7274954 wd:Q7284804 wd:Q7284810 wd:Q7284813
        wd:Q56811 wd:Q7284835 wd:Q7284945
      }
    }
    BIND("describedBySource-wrongType" AS ?violationType)
    BIND("described-by-source value is not an instance of an allowed publication type" AS ?detail)
  }
  UNION
  {
    # 4. `described by source` role qualifier not in the allowed set
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P286 ?stmt . ?stmt ps:P286 ?relatedValue ; pq:P560 ?role .
    FILTER (?role NOT IN ( wd:Q6672366, wd:Q6480405, wd:Q6672344, wd:Q6672349, wd:Q6775621, wd:Q6825292, wd:Q6825298 ))
    BIND("describedBySource-invalidRole" AS ?violationType)
    BIND(CONCAT("described-by-source role qualifier is not an allowed value: ", STR(?role)) AS ?detail)
  }
  UNION
  {
    # 5. `nondimensionalized by` (P1658) value is neither a quantity nor quantity kind
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1658 ?stmt . ?stmt ps:P1658 ?relatedValue .
    FILTER NOT EXISTS {
      { ?relatedValue wdt:P31 wd:Q6534237 . }
      UNION
      { ?relatedValue wdt:P31 wd:Q6534245 . }
    }
    BIND("nondimensionalizedBy-wrongType" AS ?violationType)
    BIND("nondimensionalized-by value is neither an instance of quantity nor quantity kind" AS ?detail)
  }
  UNION
  {
    # 6. `specialized by` (P1684) value must not itself be a quantity kind --
    #     a quantity kind cannot be specialized by another quantity kind
    ?item wdt:P31 wd:Q6534245 . ?item wdt:P1495 wd:Q6534265 .
    ?item p:P1684 ?stmt . ?stmt ps:P1684 ?relatedValue .
    ?relatedValue wdt:P31 wd:Q6534245 .
    BIND("specializedBy-quantityKindByQuantityKind" AS ?violationType)
    BIND("specialized-by value is itself an instance of quantity kind -- a quantity kind cannot be specialized by another quantity kind" AS ?detail)
  }
}
ORDER BY ?violationType ?item
""",
    ),
]


def run_query(endpoint, query, timeout):
    # POST (query + format in the URL-encoded request body)
    data = urllib.parse.urlencode({"query": query, "format": "json"}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Accept": "application/sparql-results+json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "MathModDB-validate/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    return json.loads(body)


def extract_rows(result_json):
    bindings = result_json.get("results", {}).get("bindings", [])
    rows = []
    for b in bindings:
        row = {}
        for var in ("violationType", "item", "relatedValue", "detail"):
            val = b.get(var)
            row[var] = val.get("value", "") if val else ""
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(
        description="Report MathModDB SPARQL validation violations (only violations, if any)."
    )
    parser.add_argument(
        "--csv", metavar="FILE", help="also write every violation row to this CSV file"
    )
    parser.add_argument(
        "--endpoint",
        default=DEFAULT_ENDPOINT,
        help=f"SPARQL endpoint to query (default: {DEFAULT_ENDPOINT})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"HTTP timeout in seconds per query (default: {DEFAULT_TIMEOUT})",
    )
    args = parser.parse_args()

    all_rows = []
    any_violations = False
    had_error = False

    print(f"MathModDB validation report -- endpoint: {args.endpoint}")
    print("=" * 70)

    for name, query in QUERIES:
        print()
        print(f"### {name}")

        try:
            result_json = run_query(args.endpoint, query, args.timeout)
        except urllib.error.HTTPError as err:
            print(f"  ERROR: HTTP {err.code} -- {err.reason}")
            had_error = True
            continue
        except urllib.error.URLError as err:
            print(f"  ERROR: could not reach endpoint -- {err.reason}")
            had_error = True
            continue
        except json.JSONDecodeError as err:
            print(f"  ERROR: could not parse response as JSON -- {err}")
            had_error = True
            continue

        rows = extract_rows(result_json)

        if not rows:
            print("  No violations.")
            continue

        any_violations = True
        print(f"  {len(rows)} violation(s):")
        for row in rows:
            all_rows.append({"query": name, **row})
            print(f"    [{row['violationType']}] {row['item']}")
            if row["relatedValue"]:
                print(f"        relatedValue: {row['relatedValue']}")
            print(f"        detail: {row['detail']}")

    print()
    print("=" * 70)
    if had_error:
        print("Completed with errors on one or more queries -- see above.")
    if not any_violations:
        print("No violations found across any category.")
    else:
        print(f"Total violations: {len(all_rows)}")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f, fieldnames=["query", "violationType", "item", "relatedValue", "detail"]
            )
            writer.writeheader()
            writer.writerows(all_rows)
        print(f"Wrote {len(all_rows)} row(s) to {args.csv}")

    sys.exit(1 if had_error else 0)


if __name__ == "__main__":
    main()