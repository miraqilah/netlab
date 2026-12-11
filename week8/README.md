## Week 8: YANG

- **Explaination:** 
    - **Which rules could you not express in YANG, or only awkwardly? Where should they live instead, and why there? (Try 10.NN.40.5/24 — a prefix with host bits set — against your model, and against the lab API.)**
        - A prefix with host bits set, such as 10.80.40.5/24 (should be 10.80.40.0/24). My `own-prefix` typedef (an `inet:ipv4-prefix` plus a pattern for 10.80.) accepts it: 
        - [validate.py printed ...]. The pattern only checks the text, and YANG/XPath 1.0 can't do bit arithmetic on an address. 
        - The lab API [accepted it / answered ... with status ...]. Rules like this belong in the code that applies the change, and in the API: it is the last line of defence and must check everything itself, and it knows the real semantics of an address. 
        - The model handles the shape; code handles arithmetic.
        - Other rules that need more than one entry or the live device are also better in code: an entry that can never match because an earlier one covers it, or checking that a VLAN really exists on the device.


    - **Your address rule is about your own block. How would one model, shared by the whole class, express "addresses from the owner's block"?**
        - My pattern hard-codes `10.80.`, so it only fits my block. A typedef can't see other nodes, but a `must` can. A shared model would put a `must` on `src` and `dst` that builds the block from the student's own `student-id-last4` node, using `starts-with()` and `number()` (number() drops a leading zero, as the NN rule needs). The block then comes from the data and not from the module, so one module serves everyone. I did not test this expression in my module.


    - **In Week 7's lab API, which data would be config false if it had a YANG model? Name three things.**
        - The `id` of every ACL entry (1, 2, 3, ... in the API's reply): the server assigns it. My intent.yaml never contains one, and sync.py only uses it to delete an entry.
        - The audit log (`/api/v1/lab/audit`: `writes`, and `items` with `seq`, `time`, `method`, `path`): the server fills it, no client sets it.
        - VLAN 1 `default`: the API creates it itself, and sync.py never creates or deletes it, so it is system data and not part of my intent.
    Only the VLANs (id, name) and the ACL fields action, src, dst, protocol, port and description are configuration: they are what sync.py sets.


    - **Week 7's API answered a bad VLAN with a 422. If the API validated against your model, what would that answer tell the client that it can't now?**  
        - For VLAN 4095 the API answered `422 id must be a VLAN number from 1 to 4094`: one English sentence. The client can't tell which node failed (no path such as /vlans/vlan[id='4095']/id), which kind of rule failed (a range, a pattern, min-elements, a must), or what is allowed, except by reading the text. An API that validated against my model could return what yanglint returns: the path of the node and the rule's message, in a form a program can read. The two checks also disagree: the API says 1 to 4094, my model says 2 to 4094, because VLAN 1 belongs to the API.


    - **Which change in G4 would break your sync.py, or someone else's client — and why didn't yours?**
        - Removing the leaf `dst`. sync.py sends `dst` in every ACL entry, and validate.py copies it into the JSON, so the new model would reject all my intents, and every other client that sends `dst`. pyang flagged it: `the leaf 'dst', defined at old/wic2005-intent.yang:98 is illegally removed` (evidence/update.txt). My real revision 2 didn't break it because it only adds a revision and an optional leaf, `log`: data without `log` is still valid, which `validate.py intent.yaml` and `sh run_tests.sh` confirmed after the change.
    

    - **Your network later gains a measured value for each entry, such as the round-trip time to a server. Is it configuration or state? How is that marked in YANG, and which NMDA datastore would you read it from?** 
        - It's state: the device measures it, nobody configures it. In YANG it is `leaf rtt { type uint32; units "ms"; config false; }` in `entry`, shown as `ro` in the tree. It can't be in <running> or <candidate>: those hold configuration only (as in Step 6, where yanglint with `-t config` rejected `clients` in wifi-clients.json). I would read it from <operational>, which holds configuration and state together.


- **AI use**
    - **Tool:** Claude (Anthropic), through the claude.ai chat.
    - **Assignment** ChatGPT helped me with:
        - explained the lab steps; drafted wic2005-intent.yang; wrote to_json() and the gate in sync.py; suggested the test cases and the revision 2 edit; drafted answers.
        - **What I did:** [ran every command; wrote and edited the 8 bad test files by hand; checked each result; ran the experiments for Q1 and Q4; rewrote the answers in my own words.]