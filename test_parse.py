def test_parse():
    ensembl_species = "homo_sapiens, mus_musculus"
    ensembl_genes = "TP53\nBRCA1\n\nTrp53\nBrca1"
    
    species_list = [s.strip() for s in ensembl_species.split(',') if s.strip()]
    gene_blocks = [block.strip() for block in ensembl_genes.replace('\r\n', '\n').split('\n\n') if block.strip()]
    
    print(species_list)
    print(gene_blocks)
    
    def get_species_prefix(species_name: str) -> str:
        sn = species_name.strip().lower()
        parts = sn.split('_')
        if len(parts) >= 2:
            return f"{parts[0][0]}{parts[1][:2]}"
        elif len(sn) >= 3:
            return sn[:3]
        return sn

    for current_species, gene_block in zip(species_list, gene_blocks):
        prefix = get_species_prefix(current_species)
        gene_list = [g.strip() for g in gene_block.split('\n') if g.strip()]
        print(f"Prefix: {prefix}")
        for g in gene_list:
            print(f"  {prefix}_{g}")

test_parse()
