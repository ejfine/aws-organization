# ============== WARNING ==============================================================================
# File is managed by copier template: gh:LabAutomationAndScreening/copier-aws-organization.git
# See .config/.copier-managed-files.json for details.
#
# You are welcome to make changes to this file in your repo if they are custom to your project,
# but if the change should be shared with other projects, please backport it to the template repo.
# =====================================================================================================
from .legacy_biotasker import create_legacy_biotasker
from .lib import AwsWorkload
from .lib import CommonWorkloadKwargs
from .lib import OrganizationalUnits


def create_workloads(
    *,
    org_units: OrganizationalUnits,
    common_workload_kwargs: CommonWorkloadKwargs,
    workloads: list[AwsWorkload],
) -> None:
    """Define workloads.

    Example:
    ```
    workloads.append(
        AwsWorkload(
            workload_name="skynet",
            prod_ou=org_units.non_qualified_workload_prod,
            prod_account_name_suffixes=["production"],
            staging_account_name_suffixes=["staging"],
            dev_account_name_suffixes=["development"],
            dev_ou=org_units.non_qualified_workload_dev,
            staging_ou=org_units.non_qualified_workload_staging,
            **common_workload_kwargs,
        )
    )
    ```
    """
    create_legacy_biotasker(org_units, common_workload_kwargs)
    workloads.append(
        AwsWorkload(
            workload_name="elifine-com",
            prod_ou=org_units.non_qualified_workload_prod,
            prod_account_name_suffixes=["production"],
            staging_account_name_suffixes=["staging"],
            dev_account_name_suffixes=["development"],
            dev_ou=org_units.non_qualified_workload_dev,
            staging_ou=org_units.non_qualified_workload_staging,
            **common_workload_kwargs,
        )
    )
    workloads.append(
        AwsWorkload(
            workload_name="rytermedia-com",
            prod_ou=org_units.non_qualified_workload_prod,
            prod_account_name_suffixes=["production"],
            dev_ou=org_units.non_qualified_workload_dev,
            staging_ou=org_units.non_qualified_workload_staging,
            **common_workload_kwargs,
        )
    )
