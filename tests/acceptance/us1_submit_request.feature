# The QA sheet US1QATest of the user-story workbook, as executable acceptance tests.
Feature: US1 Submit Student Request
  As a student, I want to submit a request to the university support system
  so that my question or problem is registered and can be processed.

  Scenario: US1-1 Submit a valid request
    Given the student is logged in and the request form is available
    When the student enters the subject "Portal login" and the description "I can't log in to the student portal, the password reset link does not work" and selects Submit
    Then the system validates the data, creates the request and assigns a unique request ID
    And the system displays a confirmation with the ID, the subject "Portal login" and the status "New"

  Scenario: US1-2 Required field validation
    Given the student is on the request form
    When the student leaves the subject empty and selects Submit
    Then the system prevents submission and clearly indicates the missing required field "subject"
    And no request is stored

  Scenario: US1-3 Request persistence
    Given a valid request with the subject "Wi-Fi in the library" has been submitted
    When the student opens the request list
    Then the newly created request appears with its ID, the subject "Wi-Fi in the library" and the status "New"
