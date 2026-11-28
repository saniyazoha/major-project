# Step 3: Manual Evaluation Worksheet

**Project:** AI-Based Learning Analytics for Smart Classroom (Sabha)  
**Branch:** `feat/paper-evaluation`  
**Evaluation Protocol:** Dual-Annotator Blinded Assessment (Rater 1 and Rater 2)  
**Scoring Criteria:** 5-Point Likert Scale (1 = Poor, 2 = Marginal, 3 = Acceptable, 4 = Good, 5 = Excellent)

---

## Instructions for Human Annotators

1. **Section A (Kanglish Error Alignment):**  
   Review each numbered utterance pair from the code-switched Kanglish audio (`mix_01` and `mix_02`). Compare the **Human Ground-Truth Reference** against **System A's Speech-to-English Output**.  
   For every differing phrase, tag the nature of the variation using one of the four categories:
   - `[VP]` **Valid Paraphrase:** Legitimate cross-lingual translation difference that preserves 100% of the educational meaning.
   - `[TE]` **Term Error:** Technical keyword corrupted, substituted with an incorrect domain term, or misspelled.
   - `[OM]` **Omission:** Spoken concept or pedagogical clause was skipped/dropped by the ASR decoder.
   - `[HL]` **Hallucination:** System generated phantom words, phrases, or clauses not present in the spoken lecture.

2. **Section B (Study-Material Quality Audit):**  
   Review each generated Flashcard, Quiz MCQ, and Glossary item against its corresponding lecture transcript. Rate on a 1–5 scale:
   - **Correctness (1–5):** Is the factual, technical, and mathematical content accurate?
   - **Groundedness (1–5):** Is the content strictly derived from the spoken lecture without ungrounded extrapolation?
   - **Clarity (1–5):** Is the phrasing grammatically sound, concise, and pedagogically effective for students?

3. **Section C (Human–Human Inter-Annotator Translation Floor):**  
   Rater 2 independently listens to `mix_01.wav` and `mix_02.wav` and produces their own English translation text (saving to `evaluation/ground_truth/mix_01_rater2.txt` and `mix_02_rater2.txt`) to establish the empirical human translation variance floor.

---

# Section A: Kanglish Translation Error Alignment & Taxonomy

### Sample 1: `mix_01.wav` (DBMS Introduction & Library Analogy)
**Subject:** Database Management Systems | **Duration:** 60.00 s | **Total Reference Words:** 134

#### Utterance 1
- **Ground Truth (Ref):** `Hi everyone, Namaskara.`
- **System A Output (Hyp):** `Hi everyone, Namaskara`
- **Diff:** Identical (minor punctuation).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 2
- **Ground Truth (Ref):** `Today let's see what DBMS is.`
- **System A Output (Hyp):** `Today we will see what is DBMS`
- **Differing Phrase:** *"let's see what DBMS is"* vs. *"we will see what is DBMS"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 3
- **Ground Truth (Ref):** `DBMS stands for Database Management System.`
- **System A Output (Hyp):** `DBMS stands for Database Management System`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 4
- **Ground Truth (Ref):** `Before learning DBMS, you should know about another important concept.`
- **System A Output (Hyp):** `Before learning DBMS, you should know about another important concept`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 5
- **Ground Truth (Ref):** `What is that? Database.`
- **System A Output (Hyp):** `That is Database`
- **Differing Phrase:** *"What is that? Database."* vs. *"That is Database"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 6
- **Ground Truth (Ref):** `Database means whatever data we store—now it could be our users' data, employee data, student data—whatever this data is, storing it in a structured way, organized way is database.`
- **System A Output (Hyp):** `Database is the database which stores data whether it is users data, employee data, student data This data is stored in a structured way, in an organized way database.`
- **Differing Phrases:**
  1. *"whatever data we store"* vs. *"the database which stores data"*
  2. *"storing it in a structured way, organized way is database"* vs. *"This data is stored in a structured way, in an organized way database"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 7
- **Ground Truth (Ref):** `Whatever values are in this database, managing them, creating them, helping to access them, administrating them—all of this is called Database Management System.`
- **System A Output (Hyp):** `The database manages the values of the database, creates them, helps to access them, and administers them. All of this is called database management system.`
- **Differing Phrase:** Active verbal phrasing (*"The database manages..."*) vs. participial clause (*"managing them, creating them..."*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 8
- **Ground Truth (Ref):** `Before continuing the video, whoever hasn't subscribed to the MicroDegree YouTube channel yet, please subscribe.`
- **System A Output (Hyp):** `Before we move on to the video, please subscribe to the micro degree youtube channel.`
- **Differing Phrase:** Condensed channel subscription call-to-action (*"Before we move on to the video"*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 9
- **Ground Truth (Ref):** `I'll give one simple example for this.`
- **System A Output (Hyp):** `I will give you a simple example.`
- **Differing Phrase:** *"I will give you a simple example"* vs. *"I'll give one simple example for this"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 10
- **Ground Truth (Ref):** `Think of this database as a digital library.`
- **System A Output (Hyp):** `Consider this database as a digital library.`
- **Differing Phrase:** *"Consider this database as"* vs. *"Think of this database as"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 11
- **Ground Truth (Ref):** `To manage this library, we need a librarian.`
- **System A Output (Hyp):** `To manage this library, we need a librarian.`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 12
- **Ground Truth (Ref):** `So this Database Management System is also like that.`
- **System A Output (Hyp):** `So, the database management system is also the same.`
- **Differing Phrase:** *"is also the same"* vs. *"is also like that"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

---

### Sample 2: `mix_02.wav` (Database Models: SQL, NoSQL, OODBMS, Graph)
**Subject:** Database Management Systems | **Duration:** 84.86 s | **Total Reference Words:** 191

#### Utterance 1
- **Ground Truth (Ref):** `When storing data in columns, we use SQL, meaning Structured Query Language.`
- **System A Output (Hyp):** `and store it in 1000 columns and here we are using SQL Structured Query Language`
- **Differing Phrase:** Initial acoustic misrecognition at onset (*"and store it in 1000 columns"* vs. *"When storing data in columns"*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 2
- **Ground Truth (Ref):** `Using these queries, we can perform data manipulations.`
- **System A Output (Hyp):** `using these queries we can do data manipulations`
- **Differing Phrase:** *"we can do"* vs. *"we can perform"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 3
- **Ground Truth (Ref):** `Examples for this include MySQL, Oracle, and SQL Server.`
- **System A Output (Hyp):** `to give an example MySQL, Oracle and SQL Server`
- **Differing Phrase:** *"to give an example"* vs. *"Examples for this include"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 4
- **Ground Truth (Ref):** `Next one is NoSQL DBMS.`
- **System A Output (Hyp):** `next one is NoSQL DBMS`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 5
- **Ground Truth (Ref):** `NoSQL means it is not in a table format, and it is a bit flexible.`
- **System A Output (Hyp):** `NoSQL is not in table format it is a bit flexible`
- **Differing Phrase:** Dropped connector *"means it"*.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 6
- **Ground Truth (Ref):** `That means it is either semi-structured or unstructured.`
- **System A Output (Hyp):** `it is either semi-structured or no structure`
- **Differing Phrase:** *"no structure"* vs. *"unstructured"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 7
- **Ground Truth (Ref):** `Examples for this include Redis and MongoDB.`
- **System A Output (Hyp):** `to give an example Redis and MongoDB.`
- **Differing Phrase:** *"to give an example"* vs. *"Examples for this include"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 8
- **Ground Truth (Ref):** `Next one is Object-Oriented DBMS.`
- **System A Output (Hyp):** `Next one is Object Oriented DBMS.`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 9
- **Ground Truth (Ref):** `If you know Java, you will know what the importance of an object is in Java.`
- **System A Output (Hyp):** `If you know Java, you know the importance of the object in Java.`
- **Differing Phrase:** *"you know the importance of the object"* vs. *"you will know what the importance of an object is"*
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 10
- **Ground Truth (Ref):** `Very, very similar to that, data here is identified as objects, meaning it is stored as objects with attributes and methods.`
- **System A Output (Hyp):** `So very very similar to that, here data is identified as objects, stored as objects with attributes and methods.`
- **Differing Phrase:** Minor word ordering change.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 11
- **Ground Truth (Ref):** `Where is this used?`
- **System A Output (Hyp):** `Where do we use this?`
- **Differing Phrase:** Active pronoun framing (*"Where do we use this?"* vs. passive *"Where is this used?"*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 12
- **Ground Truth (Ref):** `When there is very complex logic and a very complex database, it is stored as objects like this.`
- **System A Output (Hyp):** `When we have a very complex logic and database, we store it as objects.`
- **Differing Phrase:** Syntactic rephrasing (*"When we have... we store"* vs. *"When there is... it is stored"*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 13
- **Ground Truth (Ref):** `Examples for this include ObjectStore and Versant.`
- **System A Output (Hyp):** `An example for this is object store and word send.`
- **Differing Phrases:**
  1. *"An example for this is"* vs. *"Examples for this include"*
  2. *"word send"* vs. *"Versant"* (Acoustic misrecognition of specialized proprietary OODBMS product name).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 14
- **Ground Truth (Ref):** `Next one is Graph DBMS.`
- **System A Output (Hyp):** `Next one is graph DBMS.`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 15
- **Ground Truth (Ref):** `In Graph DBMS, data is stored as nodes and relationships.`
- **System A Output (Hyp):** `In graph DBMS, data is stored as nodes and relationships.`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 16
- **Ground Truth (Ref):** `What is this ideal for? For analyzing relationships and networks.`
- **System A Output (Hyp):** `So, for this, it is ideal to analyze relationships and networks`
- **Differing Phrase:** Conversational connector variation.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 17
- **Ground Truth (Ref):** `Now, to see how one piece of data is related to another piece of data, it is very, very ideal.`
- **System A Output (Hyp):** `and to see how one data is related to another data. It is very very ideal.`
- **Differing Phrase:** Minor colloquial phrasing (*"one data"* vs. *"one piece of data"*).
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

#### Utterance 18
- **Ground Truth (Ref):** `A very, very popular example for this is Neo4j.`
- **System A Output (Hyp):** `A very very popular example for this is Neo4j.`
- **Diff:** Identical.
- **Rater 1 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`
- **Rater 2 Tag:** `[ ] Valid Paraphrase  [ ] Term Error  [ ] Omission  [ ] Hallucination`

---

# Section B: Study-Material Quality Audit (31 Items)

Rate each item on a 1–5 scale:  
*(1 = Unacceptable / Incorrect, 2 = Deficient, 3 = Acceptable, 4 = Good, 5 = Exemplary)*

## 1. Clip `eng_01` (Supervised Learning: Classification vs. Regression)

### Flashcard 1 (`FC-ENG01-01`)
- **Question:** What is the primary operational distinction between classification and regression in supervised learning?
- **Answer:** Classification models predict a discrete categorical class label (e.g., spam vs. not spam, basketball vs. football), whereas regression models predict a continuous numerical value (e.g., temperature, real-estate price).

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Quiz MCQ 1 (`QZ-ENG01-01`)
- **Question:** Predicting tomorrow's ambient temperature in degrees Celsius based on meteorological features is an example of which machine learning task?
- **Options:**  
  A) Classification  
  B) Regression  
  C) Clustering  
  D) Dimensionality Reduction  
- **Correct Answer:** B) Regression
- **Explanation:** Because temperature is a continuous numerical variable rather than a discrete category, the task is framed as regression.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Glossary Terms (`eng_01`)
#### `GL-ENG01-01`: Supervised Learning
*A machine learning paradigm where models are trained on labeled datasets containing both input features and corresponding ground-truth target outputs.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-ENG01-02`: Classification
*A supervised learning problem formulation where the target output variable belongs to a discrete, finite set of categorical classes.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-ENG01-03`: Regression
*A supervised learning problem formulation where the target output variable is a continuous quantitative value on the real number line.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-ENG01-04`: Discrete Output Variable
*A target variable taking on distinct, separate qualitative values or integer categories rather than arbitrary fractions.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-ENG01-05`: Continuous Output Variable
*A target variable that can assume any numerical value within a given measurement interval.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

---

## 2. Clip `eng_02` (Artificial Neural Networks: Significance & Foundation)

### Flashcard 1 (`FC-ENG02-01`)
- **Question:** What is an Artificial Neural Network (ANN)?
- **Answer:** An interconnected computational system inspired by biological neural networks, capable of learning non-linear input-output mappings through interconnected processing nodes.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 2 (`FC-ENG02-02`)
- **Question:** Why have Artificial Neural Networks matured significantly in recent years?
- **Answer:** Advances in high-performance computing, expanded algorithmic understanding, and widespread application potential across computer vision, speech, and analytics.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 3 (`FC-ENG02-03`)
- **Question:** What architectural role does high-performance computing play in modern neural network implementations?
- **Answer:** It provides the parallel computational capacity required to execute matrix multiplications and gradient updates over massive feature spaces efficiently.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Quiz MCQ 1 (`QZ-ENG02-01`)
- **Question:** The architectural concept of artificial neural networks is primarily inspired by which biological system?
- **Options:** A) Circulatory system, B) Biological brain and nervous system, C) Musculoskeletal system, D) Cellular respiratory chain
- **Correct Answer:** B) Biological brain and nervous system
- **Explanation:** ANNs model computational units after biological neurons and synaptic interconnections.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Quiz MCQ 2 (`QZ-ENG02-02`)
- **Question:** What primary capability distinguishes artificial neural networks from simple linear models?
- **Options:** A) Ability to approximate complex non-linear mathematical functions, B) Sole reliance on static conditional statements, C) Requirement for manual hardcoded lookup tables, D) Inability to process multidimensional data
- **Correct Answer:** A) Ability to approximate complex non-linear mathematical functions
- **Explanation:** Through activation functions and layered connectivity, ANNs serve as universal non-linear function approximators.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Glossary Terms (`eng_02`)
#### `GL-ENG02-01`: Artificial Neural Network (ANN)
*A distributed parallel processing model composed of interconnected units (neurons) that adaptively transforms inputs via weighted parameters.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-ENG02-02`: High-Performance Computing (HPC)
*The aggregation of computing power using parallel computing architectures to solve computationally intensive problems in neural training.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

---

## 3. Clip `mix_01` (DBMS Introduction & Digital Library Analogy)

### Flashcard 1 (`FC-MIX01-01`)
- **Question:** What does the acronym DBMS represent?
- **Answer:** Database Management System.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 2 (`FC-MIX01-02`)
- **Question:** How is a database defined in the lecture?
- **Answer:** A structured and organized repository used to store, manage, and retrieve institutional data, such as user, employee, or student records.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 3 (`FC-MIX01-03`)
- **Question:** In the teacher's educational analogy, how does a digital library relate to a DBMS?
- **Answer:** The database corresponds to the digital library holding books and resources, while the DBMS corresponds to the librarian who organizes, indexes, and retrieves those resources.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Quiz MCQ 1 (`QZ-MIX01-01`)
- **Question:** According to the analogy presented in the lecture, who or what represents the Database Management System (DBMS)?
- **Options:** A) The books on the shelves, B) The library catalog cards, C) The librarian managing access and storage, D) The readers visiting the library
- **Correct Answer:** C) The librarian managing access and storage
- **Explanation:** The librarian controls organization, insertion, and retrieval, mirroring the operational functions of a DBMS.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Glossary Terms (`mix_01`)
#### `GL-MIX01-01`: Database Management System (DBMS)
*A software suite designed to define, manipulate, retrieve, and manage data stored within structured database repositories.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-MIX01-02`: Database
*An organized, structured collection of digital records maintained for reliable retrieval and updates.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-MIX01-03`: Digital Library Analogy
*A pedagogical framework where the data storage repository is viewed as a digital library and the governing management system as the librarian.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

---

## 4. Clip `mix_02` (Database Models: SQL, NoSQL, OODBMS, Graph)

### Flashcard 1 (`FC-MIX02-01`)
- **Question:** What role does SQL serve in relational database systems?
- **Answer:** Structured Query Language (SQL) enables querying, updating, and manipulating data stored in tabular row-and-column structures.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 2 (`FC-MIX02-02`)
- **Question:** How does a NoSQL database differ from a relational database?
- **Answer:** NoSQL systems (e.g., MongoDB, Redis) accommodate semi-structured or unstructured data with flexible schemas rather than rigid relational tables.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 3 (`FC-MIX02-03`)
- **Question:** How do Object-Oriented DBMS interact with modern programming environments like Java?
- **Answer:** They persist application entities directly as native language objects with encapsulated attributes and methods, bypassing table-object mapping layers.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Flashcard 4 (`FC-MIX02-04`)
- **Question:** What fundamental data modeling primitives are utilized in a Graph DBMS like Neo4j?
- **Answer:** Nodes representing discrete entities and relationships (edges) representing connections between them.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Quiz MCQ 1 (`QZ-MIX02-01`)
- **Question:** MongoDB and Redis are representative examples of which database architecture category?
- **Options:** A) Relational SQL DBMS, B) NoSQL DBMS, C) Flat-file sequential storage, D) Hierarchical network DBMS
- **Correct Answer:** B) NoSQL DBMS
- **Explanation:** MongoDB (document store) and Redis (key-value store) are foundational NoSQL technologies designed for flexible, non-relational schemas.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

### Quiz MCQ 2 (`QZ-MIX02-02`)
- **Question:** Which database model is specifically architected to analyze interconnected network topologies and relationships?
- **Options:** A) Relational DBMS (e.g., MySQL), B) Graph DBMS (e.g., Neo4j), C) Object-Oriented DBMS (e.g., Versant), D) Columnar analytical store
- **Correct Answer:** B) Graph DBMS (e.g., Neo4j)
- **Explanation:** Graph DBMS treat entity relationships as first-class citizens using nodes and directed edges, making network graph traversals highly efficient.

| Dimension | Rater 1 Score (1–5) | Rater 2 Score (1–5) | Annotator Notes |
| :--- | :---: | :---: | :--- |
| **Correctness** | `[  ]` | `[  ]` | |
| **Groundedness** | `[  ]` | `[  ]` | |
| **Clarity** | `[  ]` | `[  ]` | |

---

### Glossary Terms (`mix_02`)
#### `GL-MIX02-01`: Structured Query Language (SQL)
*A standardized programming language employed for managing and querying relational databases organized into rows and columns.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-MIX02-02`: NoSQL DBMS
*A class of non-relational database management systems designed for horizontal scalability and flexible schema modeling of unstructured or semi-structured data.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-MIX02-03`: Object-Oriented DBMS (OODBMS)
*A database system where information is represented in the form of objects as used in object-oriented programming (encapsulating attributes and methods).*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

#### `GL-MIX02-04`: Graph DBMS
*A specialized database model that represents and stores data entities as nodes and interconnecting relationships as edges, optimized for network traversal.*
- R1: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]` | R2: Corr `[ ]`, Grnd `[ ]`, Clar `[ ]`

---

# Section C: Human–Human Inter-Annotator Translation Floor

To compute the empirical **Human–Human translation variance ceiling** (establishing that two independent human translators also produce a non-zero lexical WER when translating conversational code-switched lectures into English):

1. **Rater 2 Protocol:**
   - Listen to `evaluation/samples/mix_01.wav` and produce an independent verbatim English transcript. Save to:  
     `evaluation/ground_truth/mix_01_rater2.txt`
   - Listen to `evaluation/samples/mix_02.wav` and produce an independent verbatim English transcript. Save to:  
     `evaluation/ground_truth/mix_02_rater2.txt`
2. **Scoring Command:**  
   Execute `python evaluation/step3_score.py` to calculate human-human WER, CER, and Pearson agreement against Rater 1's ground truth.
