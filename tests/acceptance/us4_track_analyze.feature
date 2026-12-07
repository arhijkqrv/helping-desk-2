# The QA sheet US4QATest and the constraint of the story sheet.
Feature: US4 Track Request Status and Analyze Requests
  As a student, I want to track the status of my request, and as an administrator, I want request
  analytics so that progress and service performance can be monitored.

  Scenario: US4-1 Track request status
    Given the student has an existing request with the subject "Lost student ID"
    When the student opens the request details
    Then the system displays the current request status "New" and basic request information

  Scenario: US4-2 Status history
    Given a request exists and a staff member of its department is signed in
    When the staff member updates the request status to "In Progress"
    Then the new status is stored and the status history records the change

  Scenario: US4-3 Administrator analytics
    Given the administrator is authorized to view analytics and three requests have been sent
    When the administrator opens the analytics section
    Then the system displays request statistics such as volume, categories, priorities and statuses

  Scenario: US4-C Students can view only their own requests
    Given another student has a request
    When the student tries to open that request by its ID
    Then the system does not show the request of the other student
