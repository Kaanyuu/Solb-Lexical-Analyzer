/* ========================================
   STARTER PROJECT FILES
   Sample Solb programs shown in the explorer. Loaded before explorer.js.
======================================== */

const starterFiles = {
  "program.solb": `// Sample Solb program: peer-to-peer trading
import "TokenLib";

contract TradingDesk {
    asset USDC = erc20(0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48, 6);

    struct Offer {
        address seller;
        address buyer;
        uint amount;
    }
    enum Status { None, Open, Accepted, Cancelled }

    ledger(address => uint) private balance;
    roster(address, 10000) private members;
    mapping(uint => Offer) internal offers;
    uint public nextId;
    asset public serviceFee = 0.05 USDC;
    deci public feeRate = 0.025;
    bool public open = true;

    event OfferCreated(uint indexed id, address indexed seller, uint64 deadline);
    error NoSuchTrade(uint id);

    /* Constructor runs once
       when the contract is deployed */
    construct(uint start) {
        nextId = start;
    }

    def uint calculateTotal(uint amount, uint quantity) public pure {
        uint total = 0;
        for (uint i = 0; i < quantity; i++) {
            total += amount;
        }
        return total;
    }

    def uint checkTrade(uint amount) public pure {
        if (amount >= 1000) {
            return amount - 100;
        } else if (amount >= 500) {
            return amount - 50;
        } else {
            return amount;
        }
    }

    def bool verifyTrade(uint funds, uint amount) public pure {
        if (funds >= amount && amount > 0) return true;
        else return false;
    }

    def void trade(address buyer, address seller) external payable {
        uint id = offer(buyer, seller, ETH, 2, USDC, 6000, timeout(1d));
        accept(id);
        cancel(id);

        uint oid = order buy ETH {
            amount: 2;
            price: 2261 USDC;
            expiry: timeout(7d);
        }
        accept(oid, partial, ETH, 1);

        uint sid = swap(buyer, seller, DAI, 6000, USDC, 6000);
        accept(sid);
        accept(refund, USDC);

        Offer storage o = offers[id];
        Offer snap = copy offers[id];
        snap = copy offers[id];
        o.amount += 5;
        members.add(seller);
        bool known = balance.has(seller);
        uint x = (o.amount ** 2) % 7;
        deci rate = 1.5;
        x <<= 1;
        uint y = x >> 2 & 255;
        require(msg.value > 0, "Deposit required: \\"escrow\\"");
        emit OfferCreated(id, seller, 30);
        revert NoSuchTrade(id);
    }

    batch acceptOffers(uint idA, uint idB) {
        accept(idA);
        accept(idB);
    }

    refund {
        msg.sender.credit(100 USDC);
    }
}
`,

  "program_error_handling.solb": `// Solb error handling: custom errors and context keywords
contract Escrow {
    struct Offer {
        uint status;
    }
    mapping(uint => Offer) internal offers;

    event Seen(uint status);
    error InsufficientBalance(address account, uint256 available, uint256 required);
    error InsufficientGas(gascontext);       // custom error with gas context
    error TooLarge(bytecodecontext);         // custom error with bytecode context

    def void withdraw(uint id, uint amount) public {
        require(amount > 0, "Invalid amount");
        if (amount > 100) {
            revert InsufficientBalance(msg.sender, 100, amount);
        }
        Offer snap = copy offers[id];
        emit Seen(snap.status);
        Offer storage o = offers[id];
        o.status = 2;
    }
}
`,

  "program_syntax_invalid.solb": `// Syntax error demonstration (every line lexes fine, the structure is wrong)
contract Broken {
    uint public count
    def uint f(uint a) public {
        uint x = ;
        if (a > 1 {
            return a;
        }
        return a +;
    }
    def void g() public {
        offer(buyer, seller, ETH, 2, USDC);
        accept(;
        uint y = 5
    }
    uint hidden;
}
`,

  "program_invalid.solb": `// Invalid tokens demonstration
contract Bad {
    uint public _hidden = 5;
    uint public price = 1.5x;
    uint public same = 1 === 1;
    uint public count = 12abc;
    uint public big = 0xZZ;
    string public s = "never closed;
    uint public a = 5 @ 3;
    uint public b = 4 # 2;
    uint public c = $money;
    string public q = 'mismatched";
    uint public ok = 10;
}
/* this comment never ends
`,
};
