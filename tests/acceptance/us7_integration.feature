# The QA sheet US7QATest. Scenarios 2 and 3 use the end-to-end check of the System check page
# (app/system_check.py) with one of its training defects.
Feature: US7 System Integration & Quality Validation
  As a project team, we want to validate the complete request flow from submission to routing and
  tracking so that the integrated system works correctly end-to-end.

  Scenario: US7-1 Complete end-to-end request flow
    Given stories 1-4 are integrated and a student account is available
    When the student submits a request and the system processes it through classification, routing and status tracking
    Then the request keeps the same ID and relevant information throughout the complete workflow and reaches the correct department

  Scenario: US7-2 Defect detection
    Given a defect exists in one stage of the integrated workflow: "a request goes to the wrong department"
    When the end-to-end test is executed
    Then the test identifies the incorrect behavior at the stage "routing" and the defect is recorded with the expected and the actual result

  Scenario: US7-3 Regression after fix
    Given a previously detected integration defect has been fixed
    When the relevant integration and regression tests are executed again
    Then the corrected workflow passes and previously working functionality remains unaffected
