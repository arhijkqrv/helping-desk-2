# The QA sheet US3QATest and the constraint of the story sheet. The workbook calls the IT unit
# "IT Support": in the system it is "IT".
Feature: US3 Route Request to Responsible Unit
  As a university support staff member, I want the system to route each request to the responsible
  university unit and workflow so that requests reach the correct team.

  Scenario: US3-1 Route to correct department
    Given a request has a valid category and priority: "I can't log in to the student portal, the password reset link does not work"
    When the routing workflow is triggered
    Then the request is assigned to the university unit mapped to that category: "IT"
    And the request is in the queue of "IT" and not in the queue of "Finance"

  Scenario: US3-2 Notify responsible unit
    Given a request has been successfully routed to "IT"
    When the routing process completes
    Then the responsible unit receives a notification about the new request in its mailbox

  Scenario: US3-3 Manual reassignment
    Given a request is assigned to "IT" and a staff member of "IT" has permission to reassign it
    When the staff member selects another responsible unit: "Finance"
    Then the system updates the assignment to "Finance" and keeps the request available for processing
    And the request history records the move

  Scenario: US3-C A request is not lost when no routing rule matches
    Given the routing rule for the category "IT" has been removed
    When a student sends a request of that category: "I can't log in to the student portal, the password reset link does not work"
    Then the request goes to "Student Support" so that a person decides where it belongs
