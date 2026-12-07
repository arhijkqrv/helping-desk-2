# The QA sheet US6QATest (its third scenario has two branches: rate or reopen) and the
# constraints of the story sheet.
Feature: US6 Two-Way Communication and Student Feedback
  As a student, I want to exchange messages and files with the responsible department inside my
  request and rate the answer so that my problem is fully solved and service quality can be measured.

  Scenario: US6-1 Department asks for clarification
    Given a request is In Progress and the staff member needs more information from the student
    When the staff member sends a question with "After sending: wait for the student's answer"
    Then the status becomes "Waiting for student" and the deadline clock stops
    And the student sees the question with a "New answer" label

  Scenario: US6-2 Student answers with a file
    Given the request has been Waiting for student for one hour
    When the student writes an answer on the request page and attaches a PNG file
    Then the status returns to "In Progress" and the deadline moves by the waiting time
    And the staff queue shows "Student replied" with the attached file

  Scenario: US6-3a Rate a resolved request
    Given the department has resolved the request
    When the student rates the answer with 5 of 5
    Then the rating is saved and shown in analytics

  Scenario: US6-3b Reopen a resolved request
    Given the department has resolved the request
    When the student selects "The problem is not solved" within 7 days
    Then the request returns to "In Progress" in the same department

  Scenario: US6-C Internal notes and forbidden files
    Given a staff member left an internal note with a PNG file in the student's request
    When the student opens the request and tries to open the file of the note
    Then the student does not see the note and the file does not open
    And a file of a forbidden type from the student is refused
