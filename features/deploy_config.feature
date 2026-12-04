Feature: Deploy configuration uses a single config.toml

  Scenario: Using config.toml generates temporary backend and tfvars files
    Given a deploy config file with backend and site values
    When I initialise the stack with the config
    Then a temporary backend file is passed to tofu init
    And a temporary tfvars file is passed to tofu init

  Scenario: A rejected Scaleway key stops init before the backend is touched
    Given a deploy config file with backend and site values
    And Scaleway reports the key as expired
    And Cloudflare reports the token as active
    When I try to initialise the stack with the config
    Then the command stops with a credential error naming the Scaleway API key
    And neither the backend bucket nor tofu was touched

  Scenario: A Cloudflare warning lets plan continue
    Given a deploy config file with backend and site values
    And Scaleway reports the key as live
    And Cloudflare cannot be reached
    When I plan the stack with the config
    Then the Cloudflare API token is reported as unverified
    And tofu plan runs
