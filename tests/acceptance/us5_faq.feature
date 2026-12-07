# The QA sheet US5QATest. The answer about a lost card is the example answer of scripts/demo_faq.py.
Feature: US5 Self-Service FAQ and Answer Suggestions
  As a student, I want to find answers to common questions in the FAQ and see similar answers while
  I type my request so that I can solve simple problems without waiting for a department.

  Scenario: US5-1 FAQ suggestion while typing
    Given the student is logged in and the FAQ has a published answer about a lost student ID card
    When the student types "I lost my student ID card, what should I do?" in the request form
    Then the system shows the matching FAQ answer under the form before the request is sent

  Scenario: US5-2 Problem solved without a request
    Given a similar FAQ answer is shown under the request form
    When the student opens the answer and selects "Yes, I do not need to send a request"
    Then no request is created and the "Solved by the FAQ" counter in analytics increases by one

  Scenario: US5-3 Department publishes an FAQ answer
    Given a staff member of "Student Affairs" is logged in and opens the FAQ editor
    When the staff member adds a question and an answer for the department's category and publishes it
    Then the answer appears on the FAQ page in its language and can be found by search
    And staff of another department cannot change it
