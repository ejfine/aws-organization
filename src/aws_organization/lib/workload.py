# ============== WARNING ==============================================================================
# File is managed by copier template: gh:LabAutomationAndScreening/copier-aws-organization.git
# See .config/.copier-managed-files.json for details.
#
# You are welcome to make changes to this file in your repo if they are custom to your project,
# but if the change should be shared with other projects, please backport it to the template repo.
# =====================================================================================================
import logging
from collections.abc import Iterable

from ephemeral_pulumi_deploy.utils import common_tags
from ephemeral_pulumi_deploy.utils import common_tags_native
from lab_auto_pulumi import WORKLOAD_INFO_SSM_PARAM_PREFIX
from lab_auto_pulumi import AwsAccountInfo
from lab_auto_pulumi import AwsLogicalWorkload
from lab_auto_pulumi import WorkloadLifecycle
from pulumi import ComponentResource
from pulumi import Output
from pulumi import ResourceOptions
from pulumi_aws.iam import GetPolicyDocumentResult
from pulumi_aws.iam import GetPolicyDocumentStatementArgs
from pulumi_aws.iam import get_policy_document
from pulumi_aws_native import Provider
from pulumi_aws_native import ProviderAssumeRoleArgs
from pulumi_aws_native import iam
from pulumi_aws_native import organizations
from pulumi_aws_native import ssm
from typing_extensions import TypedDict

from .account import AwsAccount
from .constants import CENTRAL_INFRA_REPO_NAME

logger = logging.getLogger(__name__)

DEFAULT_ORG_ACCESS_ROLE_NAME = "OrganizationAccountAccessRole"


def create_pulumi_kms_role_policy_args(kms_key_arn: str) -> iam.RolePolicyArgs:
    return iam.RolePolicyArgs(
        policy_document=get_policy_document(
            statements=[
                GetPolicyDocumentStatementArgs(
                    actions=[
                        "kms:Decrypt",
                        "kms:Encrypt",  # unclear why Encrypt is required to run a Preview...but Pulumi gives an error if it's not included
                    ],
                    effect="Allow",
                    resources=[kms_key_arn],
                )
            ]
        ).json,
        policy_name="InfraKmsDecrypt",
    )


class UnknownAccountSuffixError(ValueError):
    def __init__(self, *, suffix: str, known_suffixes: list[str]):
        super().__init__(
            f"A lifecycle is given for account suffix {suffix!r}, but the workload only has accounts with these suffixes: {known_suffixes}"
        )


def resolve_account_lifecycles(
    *,
    account_name_suffixes: list[str],
    workload_lifecycle: WorkloadLifecycle,
    account_lifecycles: dict[str, WorkloadLifecycle],
) -> dict[str, WorkloadLifecycle]:
    for suffix in account_lifecycles:
        if suffix not in account_name_suffixes:
            raise UnknownAccountSuffixError(suffix=suffix, known_suffixes=account_name_suffixes)
    lifecycles: dict[str, WorkloadLifecycle] = {}
    for suffix in account_name_suffixes:
        if suffix in account_lifecycles:
            lifecycles[suffix] = account_lifecycles[suffix]
        else:
            lifecycles[suffix] = workload_lifecycle
    return lifecycles


def workload_info_is_protected(*, lifecycles_of_all_accounts: Iterable[WorkloadLifecycle]) -> bool:
    for lifecycle in lifecycles_of_all_accounts:
        if lifecycle.protects_accounts:
            return True
    return False


def _account_info(*, account: AwsAccount, lifecycle: WorkloadLifecycle) -> Output[AwsAccountInfo]:
    return account.account_info_kwargs.apply(lambda kwargs: AwsAccountInfo(**kwargs, lifecycle=lifecycle))


class AwsWorkload(ComponentResource):
    def __init__(  # noqa: PLR0913 # yes, this is a lot of arguments, but they're all kwargs
        self,
        *,
        workload_name: str,
        prod_ou: organizations.OrganizationalUnit | None = None,
        staging_ou: organizations.OrganizationalUnit | None = None,
        dev_ou: organizations.OrganizationalUnit | None = None,
        prod_account_name_suffixes: list[str] | None = None,
        staging_account_name_suffixes: list[str] | None = None,
        dev_account_name_suffixes: list[str] | None = None,
        central_infra_account: AwsAccount,
        deploy_in_workload_account_assume_role_policy: Output[GetPolicyDocumentResult],
        preview_in_workload_account_assume_role_policy: Output[GetPolicyDocumentResult],
        kms_key_arn: str,
        central_infra_provider: Provider,
        lifecycle: WorkloadLifecycle = WorkloadLifecycle.ACTIVE,
        account_lifecycles: dict[str, WorkloadLifecycle] | None = None,
    ):
        """Create the workload's accounts and what central infrastructure needs to deploy into them.

        Every account has the workload's lifecycle, except those given their own in account_lifecycles, which is keyed by
        account name suffix. That allows closing one account while the rest of the workload stays in use.

        Until an account's lifecycle reaches CLOSING_ALLOWED, the account and the roles central infrastructure uses in it
        are protected, so removing or renaming the account (which replaces it), or the whole workload, fails instead of
        closing it. The workload's SSM entry stays protected until every account has reached CLOSING_ALLOWED. Pulumi
        deletes the roles and the SSM entry before the account, so protecting the account alone would leave it open but
        unreachable from central infrastructure when a deploy runs without a preview. Pulumi keeps protection in the
        stack's state, so the deploy that sets CLOSING_ALLOWED has to happen before the one that removes the account or
        the workload.
        """
        super().__init__("labauto:aws-organization:AwsWorkload", workload_name, None)
        if account_lifecycles is None:
            account_lifecycles = {}
        all_suffixes: list[str] = []
        for suffixes in (prod_account_name_suffixes, staging_account_name_suffixes, dev_account_name_suffixes):
            if suffixes is not None:
                all_suffixes.extend(suffixes)
        lifecycle_by_suffix = resolve_account_lifecycles(
            account_name_suffixes=all_suffixes, workload_lifecycle=lifecycle, account_lifecycles=account_lifecycles
        )
        self.preview_in_workload_account_assume_role_policy = preview_in_workload_account_assume_role_policy
        self.deploy_in_workload_account_assume_role_policy = deploy_in_workload_account_assume_role_policy
        self.kms_key_arn = kms_key_arn

        self.prod_accounts: list[AwsAccount] = []
        self.staging_accounts: list[AwsAccount] = []
        self.dev_accounts: list[AwsAccount] = []
        prod_account_infos: list[Output[AwsAccountInfo]] = []
        staging_account_infos: list[Output[AwsAccountInfo]] = []
        dev_account_infos: list[Output[AwsAccountInfo]] = []

        for suffixes, ou, account_list, account_infos in [
            (prod_account_name_suffixes, prod_ou, self.prod_accounts, prod_account_infos),
            (staging_account_name_suffixes, staging_ou, self.staging_accounts, staging_account_infos),
            (dev_account_name_suffixes, dev_ou, self.dev_accounts, dev_account_infos),
        ]:
            if suffixes is None:
                continue
            assert len(suffixes) == 1, (
                f"Only a single account name suffix in each environment tier is well tested/supported currently, not {suffixes}"
            )
            assert ou is not None
            for account_name_suffix in suffixes:
                account_name = f"{workload_name}-{account_name_suffix}"
                account_lifecycle = lifecycle_by_suffix[account_name_suffix]
                protect = account_lifecycle.protects_accounts
                account_resource = AwsAccount(
                    account_name=account_name,
                    ou=ou,
                    parent=self,
                    protect=protect,
                )
                account_list.append(account_resource)
                account_infos.append(_account_info(account=account_resource, lifecycle=account_lifecycle))
                self._create_central_infra_roles(account_resource, account_name, protect=protect)

        _ = ssm.Parameter(
            f"{workload_name}-workload-info-for-central-infra",
            type=ssm.ParameterType.STRING,
            name=f"{WORKLOAD_INFO_SSM_PARAM_PREFIX}/{workload_name}",
            description="Hold the logical workload information so that Central Infra account can deploy various resources within them.",
            tags=common_tags(),
            value=Output.all(
                prod=Output.all(*prod_account_infos),
                staging=Output.all(*staging_account_infos),
                dev=Output.all(*dev_account_infos),
            ).apply(
                lambda tiers: AwsLogicalWorkload(
                    name=workload_name,
                    prod_accounts=tiers["prod"],
                    staging_accounts=tiers["staging"],
                    dev_accounts=tiers["dev"],
                ).model_dump_json()
            ),
            opts=ResourceOptions(
                provider=central_infra_provider,
                parent=central_infra_account,
                delete_before_replace=True,
                depends_on=[account.wait_after_account_create for account in self.all_accounts],
                protect=workload_info_is_protected(lifecycles_of_all_accounts=lifecycle_by_suffix.values()),
            ),
        )

    def _create_central_infra_roles(self, account_resource: AwsAccount, account_name: str, *, protect: bool):
        provider_role_arn = account_resource.account.id.apply(
            lambda x: f"arn:aws:iam::{x}:role/{DEFAULT_ORG_ACCESS_ROLE_NAME}"
        )
        assume_role = ProviderAssumeRoleArgs(role_arn=provider_role_arn, session_name="pulumi")
        account_provider = Provider(
            account_name,
            assume_role=assume_role,
            region="us-east-1",
            opts=ResourceOptions(parent=account_resource, depends_on=[account_resource.wait_after_account_create]),
        )
        _ = iam.Role(
            f"central-infra-repo-deploy-in-{account_name}",
            role_name=f"InfraDeploy--{CENTRAL_INFRA_REPO_NAME}",
            assume_role_policy_document=self.deploy_in_workload_account_assume_role_policy.json,
            managed_policy_arns=["arn:aws:iam::aws:policy/AdministratorAccess"],
            tags=common_tags_native(),
            opts=ResourceOptions(provider=account_provider, parent=account_resource, protect=protect),
        )
        _ = iam.Role(  # TODO: DRY this up with the one in program.py. and also add the necessary S3 permissions for preview
            f"central-infra-repo-preview-in-{account_name}",
            role_name=f"InfraPreview--{CENTRAL_INFRA_REPO_NAME}",
            assume_role_policy_document=self.preview_in_workload_account_assume_role_policy.json,
            managed_policy_arns=["arn:aws:iam::aws:policy/ReadOnlyAccess"],
            policies=[create_pulumi_kms_role_policy_args(self.kms_key_arn)],
            tags=common_tags_native(),
            opts=ResourceOptions(provider=account_provider, parent=account_resource, protect=protect),
        )

    @property
    def all_accounts(self) -> tuple[AwsAccount, ...]:
        return tuple(self.prod_accounts + self.staging_accounts + self.dev_accounts)


class CommonWorkloadKwargs(TypedDict, closed=True):
    central_infra_account: AwsAccount
    deploy_in_workload_account_assume_role_policy: Output[GetPolicyDocumentResult]
    preview_in_workload_account_assume_role_policy: Output[GetPolicyDocumentResult]
    kms_key_arn: str
    central_infra_provider: Provider
