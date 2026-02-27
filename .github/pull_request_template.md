
---

Please make sure that:

- The principle of least privilege is being applied (e.g. configure permissions on resource level, not project level).
- Security checks are not ignored if not needed.
  - But when ignoring security checks; it must be clearly documented (right above it) why it is being done.
- The Terraform plan output has been verified, to make sure it contains only what you expect for the changes in this PR.

For more information have a look at the [Terraform guidelines](https://kramphub.atlassian.net/wiki/spaces/CPT/pages/6386319521/Terraform+guidelines).
