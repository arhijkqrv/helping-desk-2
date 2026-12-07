# The QA sheet US2QATest. The workbook calls the course registration category "Registration": in the
# system it belongs to "Academic". The system has four priorities, and an urgent danger gets
# "Urgent", the level above "High".
Feature: US2 AI Classify and Prioritize Request
  As a student, I want AI to classify my request and detect its urgency
  so that the system can determine how the request should be handled.

  Scenario: US2-1 Correct category detection
    Given a request has been submitted with text clearly related to course registration: "I cannot register for the elective course, the registration system says the course is full"
    When the AI classification process runs
    Then the system assigns the category "Academic" and stores it with the request

  Scenario: US2-2 Urgency detection
    Given a request has been submitted with information indicating an urgent problem: "The fire alarm is ringing and there is smoke on the third floor of the dormitory"
    When the AI priority detection process runs
    Then the system assigns the priority "Urgent", one level above "High", and stores the priority
    And staff see the reason "safety risk" next to the priority

  Scenario: US2-3 Low-confidence fallback
    Given a request has been submitted with ambiguous text that does not match a category confidently: "My friend told me I should write here about my problem"
    When the AI classification process runs
    Then the system marks the request as Needs Review rather than silently making an unreliable classification
    And the request waits in the queue of "Student Support" with the workflow "Manual review"
