// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/**
 * @title AIVerifiedEscrow
 * @notice Escrow contract where an AI oracle verifies software delivery
 *         against agreed-upon requirements before releasing funds.
 *
 * Lifecycle:
 *   1. Client creates a project, depositing ETH and referencing a requirements
 #      hash.
 *   2. Contractor submits a deliverable hash (actual artifact lives off-chain).
 *   3. Off-chain AI verifier evaluates the deliverable, then calls
 *      recordVerification() with a score, confidence level, and summary hash.
 *   4. Outcome depends on score and confidence:
 *      - Score >= threshold AND high confidence -> funds auto-release
 *        (Completed)
 *      - Score <  threshold AND high confidence -> contractor may resubmit
 *        (Failed)
 *      - Low confidence on any score            -> escalated to human arbiter
 *   5. Human arbiter can approve or reject escalated projects.
 *   6. Client can reclaim funds after the deadline if project is unresolved.
 *
 * Off-chain data: Requirements documents, deliverable source code, and full AI
 * evaluation reports live off-chain. The contract stores only content hashes
 * to keep gas costs low while preserving a tamper-proof audit trail.
 *
 * PRODUCTION NOTE: This PoC assumes the verifier always receives a deliverable
 * matching the on-chain hash (happy path). A production system should record
 * hash-mismatch verification attempts on-chain to prevent accountability gaps.
 * See the whitepaper for detailed discussion. Search for "PRODUCTION:" comments
 * in this contract and in the verifier code for all such extension points.
 */
contract AIVerifiedEscrow {

    // -------------------------------------------------------------------------
    // Enums
    // -------------------------------------------------------------------------

    enum ProjectStatus {
        // Funds deposited, awaiting deliverable
        Created,
        // Contractor submitted work, awaiting verification
        DeliverableSubmitted,
        // Verification passed -- funds released to contractor
        Completed,
        // Verification failed with high confidence -- can resubmit
        Failed,
        // AI uncertain -- awaiting human arbiter decision
        EscalatedToHuman,
        // Funds returned to client (deadline passed or arbiter rejected)
        Refunded
    }

    enum Confidence {
        High,
        Low
    }

    // -------------------------------------------------------------------------
    // Structs
    // -------------------------------------------------------------------------

    /// @notice On-chain record of a verification attempt
    struct VerificationResult {
        uint8 score;            // 0-100 overall compliance score from the AI
        Confidence confidence;  // Whether the AI is confident in its assessment
        string summaryHash;     // Hash of the full off-chain evaluation report
        string modelId;         // AI model identifier (e.g. "gpt-4o-2024-11-20")
        uint256 timestamp;      // Block timestamp when recorded
    }

    /// @notice A software delivery escrow project
    struct Project {
        // Roles
        address client;         // Depositor -- pays for the software
        address contractor;     // Builder -- delivers the software
        address verifier;       // AI oracle's signing address
        address arbiter;        // Human fallback for low-confidence results

        // Financial
        uint256 amount;         // Escrowed funds in wei

        // Requirements and deliverable (off-chain references)
        string requirementsHash;
        string deliverableHash;

        // Acceptance criteria
        uint8 passThreshold;    // Minimum score (0-100) for auto-release

        // State
        ProjectStatus status;
        uint256 deadline;       // After this timestamp client can reclaim funds

        // Verification history
        VerificationResult[] verifications;
    }

    // -------------------------------------------------------------------------
    // State variables
    // -------------------------------------------------------------------------

    /// @notice All projects indexed by ID
    mapping(uint256 => Project) private _projects;

    /// @notice Counter for generating project IDs
    uint256 public projectCount;

    // -------------------------------------------------------------------------
    // Events -- form the on-chain audit trail for frontends and indexers
    // -------------------------------------------------------------------------

    event ProjectCreated(
        uint256 indexed projectId,
        address indexed client,
        address indexed contractor,
        address verifier,
        address arbiter,
        uint256 amount,
        string requirementsHash,
        uint8 passThreshold,
        uint256 deadline
    );

    event DeliverableSubmitted(
        uint256 indexed projectId,
        string deliverableHash
    );

    event VerificationRecorded(
        uint256 indexed projectId,
        uint8 score,
        Confidence confidence,
        bool passed,
        string summaryHash,
        string modelId
    );

    event FundsReleased(
        uint256 indexed projectId,
        address indexed contractor,
        uint256 amount
    );

    event FundsRefunded(
        uint256 indexed projectId,
        address indexed client,
        uint256 amount
    );

    event EscalatedToHuman(
        uint256 indexed projectId,
        string summaryHash
    );

    event ArbiterDecision(
        uint256 indexed projectId,
        bool approved,
        address indexed arbiter
    );

    event DeliverableResubmitted(
        uint256 indexed projectId,
        string newDeliverableHash
    );

    // -------------------------------------------------------------------------
    // Modifiers
    // -------------------------------------------------------------------------

    modifier onlyClient(uint256 projectId) {
        require(msg.sender == _projects[projectId].client, "Only client");
        _;
    }

    modifier onlyContractor(uint256 projectId) {
        require(msg.sender == _projects[projectId].contractor, "Only contractor");
        _;
    }

    modifier onlyVerifier(uint256 projectId) {
        require(msg.sender == _projects[projectId].verifier, "Only verifier");
        _;
    }

    modifier onlyArbiter(uint256 projectId) {
        require(msg.sender == _projects[projectId].arbiter, "Only arbiter");
        _;
    }

    // -------------------------------------------------------------------------
    // Core functions
    // -------------------------------------------------------------------------

    /**
     * @notice Create a new escrow project and deposit funds.
     * @param contractor Address of the software developer
     * @param verifier Address authorized to submit AI verification results
     * @param arbiter Address of the human fallback for escalated cases
     * @param requirementsHash Content hash of the requirements document(s)
     * @param passThreshold Minimum score (0-100) for automatic fund release
     * @param deadline Timestamp after which client can reclaim funds if unresolved
     * @return projectId The ID of the newly created project
     */
    function createProject(
        address contractor,
        address verifier,
        address arbiter,
        string calldata requirementsHash,
        uint8 passThreshold,
        uint256 deadline
    ) external payable returns (uint256 projectId) {
        require(msg.value > 0, "Must deposit funds");
        require(contractor != address(0), "Invalid contractor");
        require(verifier != address(0), "Invalid verifier");
        require(arbiter != address(0), "Invalid arbiter");
        require(passThreshold <= 100, "Threshold must be 0-100");
        require(deadline > block.timestamp, "Deadline must be in the future");
        require(bytes(requirementsHash).length > 0, "Requirements hash required");

        projectId = projectCount++;

        Project storage p = _projects[projectId];
        p.client = msg.sender;
        p.contractor = contractor;
        p.verifier = verifier;
        p.arbiter = arbiter;
        p.amount = msg.value;
        p.requirementsHash = requirementsHash;
        p.passThreshold = passThreshold;
        p.status = ProjectStatus.Created;
        p.deadline = deadline;

        emit ProjectCreated(
            projectId,
            msg.sender,
            contractor,
            verifier,
            arbiter,
            msg.value,
            requirementsHash,
            passThreshold,
            deadline
        );
    }

    /**
     * @notice Contractor submits a deliverable for verification.
     * @dev The deliverableHash should be computed off-chain from the actual
     *      artifact (e.g. SHA-256 of a git commit, zip file, or IPFS CID).
     *      The verifier will independently compute the hash and compare before
     *      proceeding with evaluation.
     *
     * PRODUCTION: Consider adding an on-chain state for hash-mismatch to
     * prevent accountability gaps when the verifier cannot match the hash.
     * See whitepaper section on verification integrity.
     */
    function submitDeliverable(
        uint256 projectId,
        string calldata deliverableHash
    ) external onlyContractor(projectId) {
        Project storage p = _projects[projectId];
        require(
            p.status == ProjectStatus.Created,
            "Project not accepting deliverables"
        );
        require(bytes(deliverableHash).length > 0, "Deliverable hash required");
        require(block.timestamp < p.deadline, "Project deadline passed");

        p.deliverableHash = deliverableHash;
        p.status = ProjectStatus.DeliverableSubmitted;

        emit DeliverableSubmitted(projectId, deliverableHash);
    }

    /**
     * @notice AI verifier records the result of evaluating the deliverable.
     * @param projectId The project being verified
     * @param score Overall compliance score 0-100
     * @param confidence Whether the AI is confident in its assessment
     * @param summaryHash Hash of the full off-chain evaluation report
     * @param modelId Identifier of the AI model used (for auditability)
     */
    function recordVerification(
        uint256 projectId,
        uint8 score,
        Confidence confidence,
        string calldata summaryHash,
        string calldata modelId
    ) external onlyVerifier(projectId) {
        Project storage p = _projects[projectId];
        require(
            p.status == ProjectStatus.DeliverableSubmitted,
            "No deliverable to verify"
        );
        require(score <= 100, "Score must be 0-100");
        require(bytes(summaryHash).length > 0, "Summary hash required");

        // Record the verification result in history
        p.verifications.push(VerificationResult({
            score: score,
            confidence: confidence,
            summaryHash: summaryHash,
            modelId: modelId,
            timestamp: block.timestamp
        }));

        bool passed = score >= p.passThreshold;

        emit VerificationRecorded(
            projectId, score, confidence, passed, summaryHash, modelId
        );

        if (confidence == Confidence.High && passed) {
            // Clear pass -- release funds to contractor
            p.status = ProjectStatus.Completed;
            _releaseFunds(projectId);
        } else if (confidence == Confidence.High && !passed) {
            // Clear fail -- contractor can resubmit
            p.status = ProjectStatus.Failed;
        } else {
            // Low confidence -- escalate to human arbiter
            p.status = ProjectStatus.EscalatedToHuman;
            emit EscalatedToHuman(projectId, summaryHash);
        }
    }

    /**
     * @notice Contractor resubmits a new deliverable after a failed verification.
     * @dev Resets the project to accept a new verification cycle.
     */
    function resubmitDeliverable(
        uint256 projectId,
        string calldata newDeliverableHash
    ) external onlyContractor(projectId) {
        Project storage p = _projects[projectId];
        require(
            p.status == ProjectStatus.Failed,
            "Can only resubmit after failure"
        );
        require(bytes(newDeliverableHash).length > 0, "Deliverable hash required");
        require(block.timestamp < p.deadline, "Project deadline passed");

        p.deliverableHash = newDeliverableHash;
        p.status = ProjectStatus.DeliverableSubmitted;

        emit DeliverableResubmitted(projectId, newDeliverableHash);
    }

    /**
     * @notice Human arbiter makes a final decision on an escalated project.
     * @param projectId The escalated project
     * @param approve True to release funds to contractor, false to refund client
     */
    function arbitrate(
        uint256 projectId,
        bool approve
    ) external onlyArbiter(projectId) {
        Project storage p = _projects[projectId];
        require(
            p.status == ProjectStatus.EscalatedToHuman,
            "Project not escalated"
        );

        emit ArbiterDecision(projectId, approve, msg.sender);

        if (approve) {
            p.status = ProjectStatus.Completed;
            _releaseFunds(projectId);
        } else {
            p.status = ProjectStatus.Refunded;
            _refundClient(projectId);
        }
    }

    /**
     * @notice Client reclaims funds after the deadline if the project is unresolved.
     * @dev Only works for projects still in Created, DeliverableSubmitted, Failed,
     *      or EscalatedToHuman states -- not Completed or already Refunded.
     */
    function refund(uint256 projectId) external onlyClient(projectId) {
        Project storage p = _projects[projectId];
        require(
            p.status != ProjectStatus.Completed &&
            p.status != ProjectStatus.Refunded,
            "Project already resolved"
        );
        require(block.timestamp >= p.deadline, "Deadline not yet reached");

        p.status = ProjectStatus.Refunded;
        _refundClient(projectId);
    }

    // -------------------------------------------------------------------------
    // View functions
    // -------------------------------------------------------------------------

    /// @notice Get core project details
    function getProject(uint256 projectId) external view returns (
        address client,
        address contractor,
        address verifier,
        address arbiter,
        uint256 amount,
        string memory requirementsHash,
        string memory deliverableHash,
        uint8 passThreshold,
        ProjectStatus status,
        uint256 deadline
    ) {
        Project storage p = _projects[projectId];
        return (
            p.client, p.contractor, p.verifier, p.arbiter,
            p.amount, p.requirementsHash, p.deliverableHash,
            p.passThreshold, p.status, p.deadline
        );
    }

    /// @notice Get the number of verification attempts for a project
    function getVerificationCount(uint256 projectId) external view returns (uint256) {
        return _projects[projectId].verifications.length;
    }

    /// @notice Get a specific verification result by index
    function getVerification(
        uint256 projectId,
        uint256 index
    ) external view returns (VerificationResult memory) {
        require(index < _projects[projectId].verifications.length, "Index out of bounds");
        return _projects[projectId].verifications[index];
    }

    // -------------------------------------------------------------------------
    // Internal helpers
    // -------------------------------------------------------------------------

    function _releaseFunds(uint256 projectId) internal {
        Project storage p = _projects[projectId];
        uint256 amount = p.amount;
        p.amount = 0; // Prevent reentrancy by zeroing before transfer

        (bool success, ) = p.contractor.call{value: amount}("");
        require(success, "Transfer to contractor failed");

        emit FundsReleased(projectId, p.contractor, amount);
    }

    function _refundClient(uint256 projectId) internal {
        Project storage p = _projects[projectId];
        uint256 amount = p.amount;
        p.amount = 0;

        (bool success, ) = p.client.call{value: amount}("");
        require(success, "Transfer to client failed");

        emit FundsRefunded(projectId, p.client, amount);
    }
}
