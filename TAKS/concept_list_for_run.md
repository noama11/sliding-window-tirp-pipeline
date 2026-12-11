# Concept ID List for Run (Final)

## 1. Labs — Level States
| ID | File | Output Values |
|---|---|---|
| 2000 | ALP_Level_State.xml | Low, Normal, High |
| 2001 | ALT_Level_State.xml | Low, Normal, High |
| 2002 | AST_Level_State.xml | Low, Normal, High |
| 2003 | Blood_Glucose_Level_State.xml | Very_Low, Low, Normal, High, Very_High |
| 2006 | Creatinine_Level_State.xml | Very_Low, Low, Normal, High, Very_High |
| 2007 | GammaGT_Level_State.xml | Low, Normal, High |
| 2008 | HCT_Level_State.xml | Low, Normal, High |
| 2009 | HGB_Level_State.xml | Very_Low, Low, Normal, High, Very_High |
| 2010 | HbA1C_Level_State.xml | Very_Low, Low, Normal, High, Very_High |
| 2012 | INR_Level_State.xml | Too_Low, Normal, Therapeutic_Range, Too_High, Dangerous |
| 2013 | PLT_Level_State.xml | Very_Low, Low, Normal, High |
| 2014 | PT_Level_State.xml | Low, Normal, High |
| 2015 | RBC_Level_State.xml | Low, Normal, High |
| 2016 | TSH_Level_State.xml | Low, Normal, High |
| 2017 | WBC_Level_State.xml | Very_Low, Low, Normal, High, Very_High |
| 2018 | aPTT_Level_State.xml | Very_Short, Normal, Moderately_Prolonged, Very_Prolonged |
| 2019 | eGFR_Level_State.xml | Normal, Stage_2, Stage_3, Stage_4, Stage_5 |

## 2. Labs — Trends
| ID | File | Output Values |
|---|---|---|
| 4000-4011 | *_TREND.xml | Decreasing, Stable, Increasing |

## 3. Vitals — Level States
| ID | File | Output Values |
|---|---|---|
| 2004 | Blood_Pressure_Diastole_State.xml | Low, Normal, Moderate, High |
| 2005 | Blood_Pressure_Systole_State.xml | Low, Normal, Moderate, High |

## 4. Vitals — Trends
| ID | Type |
|---|---|
| 4012 | Blood_Pressure_Systole_TREND |
| 4013 | Blood_Pressure_Diastole_TREND |
| 4014 | Heart_Rate_TREND |
| 4015 | eGFR_TREND |

## 5. Medication — States
| ID | File |
|---|---|
| 11000 | Apixaban_state.xml |
| 11001 | Dabigatran_state.xml |
| 11002 | Rivaroxaban_state.xml |
| 11003 | Edoxaban_state.xml |
| 11004 | Atenolol_state.xml |
| 11005 | Bisoprolol_state.xml |
| 11006 | Carvedilol_state.xml |
| 11007 | Metoprolol_state.xml |
| 11008 | Propranolol_state.xml |

## 6. Medication — Trends
| ID | File |
|---|---|
| 4016 | Dabigatran_Etexilate_TREND.xml |
| 4017 | Rivaroxaban_TREND.xml |
| 4018 | Apixaban_TREND.xml |
| 4019 | Edoxaban_TREND.xml |
| 4020 | Atenolol_TREND.xml |
| 4021 | Bisoprolol_TREND.xml |
| 4022 | Carvedilol_TREND.xml |
| 4023 | Metoprolol_TREND.xml |
| 4024 | Propranolol_TREND.xml |

## 7. Patterns & Scores
| ID | Name |
|---|---|
| 11020-11028 | Before_Visit_Patterns |
| 179 | CCI_Score |
| 1399 | CHA2DS2-VASc |
| 830 | HAS-BLED |

## 8. QA & Compliance
504, 484, 485

## 9. Contra-Indication Counts
440, 441, 449, 451

---

## Final Clean List (Copy-Paste for Run)
2000, 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009, 2010, 2012, 2013, 2014, 2015, 2016, 2017, 2018, 2019, 4000, 4001, 4002, 4003, 4004, 4005, 4010, 4011, 4012, 4013, 4014, 4015, 11000, 11001, 11002, 11003, 11004, 11005, 11006, 11007, 11008, 4016, 4017, 4018, 4019, 4020, 4021, 4022, 4023, 4024, 11020, 11021, 11022, 11023, 11024, 11025, 11026, 11027, 11028, 179, 1399, 830, 504, 484, 485, 440, 441, 449, 451

---

## Appendix: Lab Thresholds by Demographic Context
The following tables are generated directly from the Mediator core XML definitions, showing how `Level_State` values depend on Age and Gender for each lab test.

### ALT_Level_State (ID: 2001)

| Context | Low | Normal | Mild_High | Moderate_High | Very_High |
|---|---|---|---|---|---|
| Female | >= 0 AND < 7 | >= 7 AND < 34 | >= 34 AND < 68 | >= 68 AND < 102 | >= 102 AND < 1000 |
| Male | >= 0 AND < 7 | >= 7 AND < 45 | >= 45 AND < 90 | >= 90 AND < 135 | >= 135 AND < 1000 |

### AST_Level_State (ID: 2002)

| Context | Low | Normal | Mild_High | Moderate_High | Very_High |
|---|---|---|---|---|---|
| Female | >= 0 AND < 10 | >= 10 AND < 35 | >= 35 AND < 70 | >= 70 AND < 105 | >= 105 AND < 1000 |
| Male | >= 0 AND < 10 | >= 10 AND < 31 | >= 31 AND < 62 | >= 62 AND < 93 | >= 93 AND < 1000 |

### Blood_Pressure_Diastole_State (ID: 2004)

| Context | Low | Normal | Moderate | High |
|---|---|---|---|---|
| Age_18_64 | < 60 | >= 60 AND < 80 | >= 80 AND < 90 | >= 90 |
| Age_65Plus | < 60 | >= 60 AND < 80 | >= 80 AND < 90 | >= 90 |

### Blood_Pressure_Systole_State (ID: 2005)

| Context | Low | Normal | Moderate | High |
|---|---|---|---|---|
| Age_18_64 | < 90 | >= 90 AND < 120 | >= 120 AND < 130 | >= 130 |
| Age_65Plus | < 95 | >= 95 AND < 130 | >= 130 AND < 140 | >= 140 |

### Creatinine_Level_State (ID: 2006)

| Context | Very_Low | Low | Normal | High | Very_High |
|---|---|---|---|---|---|
| Female_18_64 |  | < 0.6 | >= 0.6 AND < 1.11 | >= 1.11 |  |
| Female_65Plus |  | < 0.5 | >= 0.5 AND < 1.21 | >= 1.21 |  |
| Male_18_64 |  | < 0.7 | >= 0.7 AND < 1.31 | >= 1.31 |  |
| Male_65Plus |  | < 0.6 | >= 0.6 AND < 1.41 | >= 1.41 |  |

### GammaGT_Level_State (ID: 2007)

| Context | Low | Normal | High | Very_High |
|---|---|---|---|---|
| Female_18_64 | >= 0 AND < 9 | >= 9 AND < 40 | >= 40 AND < 100 | >= 100 AND < 5000 |
| Female_65Plus | >= 0 AND < 9 | >= 9 AND < 45 | >= 45 AND < 100 | >= 100 AND < 5000 |
| Male_18_64 | >= 0 AND < 9 | >= 9 AND < 60 | >= 60 AND < 100 | >= 100 AND < 5000 |
| Male_65Plus | >= 0 AND < 9 | >= 9 AND < 65 | >= 65 AND < 100 | >= 100 AND < 5000 |

### HCT_Level_State (ID: 2008)

| Context | Low | Normal | High |
|---|---|---|---|
| Female_18_64 | >= 0 AND < 36 | >= 36 AND < 46 | >= 46 AND < 100 |
| Female_65Plus | >= 0 AND < 34 | >= 34 AND < 44 | >= 44 AND < 100 |
| Male_18_64 | >= 0 AND < 41 | >= 41 AND < 53 | >= 53 AND < 100 |
| Male_65Plus | >= 0 AND < 39 | >= 39 AND < 50 | >= 50 AND < 100 |

### HGB_Level_State (ID: 2009)

| Context | Very_Low | Low | Normal | High | Very_High |
|---|---|---|---|---|---|
| Female_18_64 |  | < 12.0 | >= 12.0 AND < 15.51 | >= 15.51 |  |
| Female_65Plus |  | < 11.5 | >= 11.5 AND < 15.01 | >= 15.01 |  |
| Male_18_64 |  | < 13.5 | >= 13.5 AND < 17.51 | >= 17.51 |  |
| Male_65Plus |  | < 13.0 | >= 13.0 AND < 17.01 | >= 17.01 |  |

### INR_Level_State (ID: 2012)

| Context | Too_Low | Normal | Therapeutic_Range | Too_High | Dangerous |
|---|---|---|---|---|---|
| Female | >= 0.5 AND < 1 | >= 1 AND < 2.5 | >= 2.5 AND < 3.5 | >= 3.5 AND < 4.5 | >= 4.5 AND < 15 |
| Male | >= 0.5 AND < 1 | >= 1 AND < 2 | >= 2 AND < 3 | >= 3 AND < 4.5 | >= 4.5 AND < 15 |

### RBC_Level_State (ID: 2015)

| Context | Low | Normal | High |
|---|---|---|---|
| Female_18_64 | >= 0 AND < 4.0 | >= 4.0 AND < 5.2 | >= 5.2 AND < 20 |
| Female_65Plus | >= 0 AND < 3.8 | >= 3.8 AND < 5.0 | >= 5.0 AND < 20 |
| Male_18_64 | >= 0 AND < 4.5 | >= 4.5 AND < 5.9 | >= 5.9 AND < 20 |
| Male_65Plus | >= 0 AND < 4.3 | >= 4.3 AND < 5.6 | >= 5.6 AND < 20 |

### TSH_Level_State (ID: 2016)

| Context | Low | Normal | High |
|---|---|---|---|
| Age_18_64 | >= 0 AND < 0.4 | >= 0.4 AND < 4.0 | >= 4.0 AND < 100 |
| Age_65Plus | >= 0 AND < 0.4 | >= 0.4 AND < 6.0 | >= 6.0 AND < 100 |

*(Note: Concepts like ALP, Blood Glucose, PLT, PT, WBC, aPTT, eGFR, HbA1C have global thresholds that are not split by age/gender in the current XML setup)*
