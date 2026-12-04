import * as React from '@theia/core/shared/react';
import { injectable } from '@theia/core/shared/inversify';
import { GettingStartedWidget } from '@theia/getting-started/lib/browser/getting-started-widget';
import { AML_LOGO_URI, PRODUCT_NAME, PRODUCT_TAGLINE } from './aml-branding';

@injectable()
export class AmlGettingStartedWidget extends GettingStartedWidget {

    protected override renderHeader(): React.ReactNode {
        return <div className='gs-header aml-header'>
            <img src={AML_LOGO_URI} alt='' className='aml-logo' />
            <div>
                <h1>{PRODUCT_NAME}</h1>
                <div className='aml-tagline'>{PRODUCT_TAGLINE}</div>
            </div>
        </div>;
    }

    // Starter examples, next to "Start": a first-time user gets a model to open in one click.
    // The ids are the examples AML Workbench ships (package.json "amlWorkbench.examples");
    // "All examples..." also lists the ones domain packs bring.
    protected override renderStart(): React.ReactNode {
        const newModel = () => this.commandRegistry.executeCommand('amlbridge.newModel');
        return <>
            {super.renderStart()}
            <div className='gs-section aml-new-model'>
                <div className='gs-action-container'>
                    <a role='button' tabIndex={0} onClick={newModel} onKeyDown={e => e.key === 'Enter' && newModel()}>New AML model...</a>
                    <span className='aml-example-detail'>a typed model in text, from a template</span>
                </div>
            </div>
            {this.renderExamples()}
        </>;
    }

    protected renderExamples(): React.ReactNode {
        const open = (id?: string) => this.commandRegistry.executeCommand('amlbridge.openExample', id);
        const example = (id: string, label: string, detail: string) =>
            <div className='gs-action-container aml-example'>
                <a role='button' tabIndex={0} title={detail}
                    onClick={() => open(id)} onKeyDown={e => e.key === 'Enter' && open(id)}>{label}</a>
                <span className='aml-example-detail'>{detail}</span>
            </div>;
        return <div className='gs-section'>
            <h3 className='gs-section-header'><i className='codicon codicon-book'></i>Start from an example</h3>
            {example('packaging-cell', 'Packaging cell', 'classes and instances in the AML Diagram')}
            {example('gearbox-ppr', 'Gearbox assembly', 'product, process and resource')}
            {example('calculations', 'Calculations', 'formulas, units and requirements')}
            {example('typed-aml', 'Typed AML', 'library classes as keywords, the strict check')}
            <div className='gs-action-container'>
                <a role='button' tabIndex={0} onClick={() => open()} onKeyDown={e => e.key === 'Enter' && open()}>All examples...</a>
            </div>
        </div>;
    }

    protected override renderHelp(): React.ReactNode {
        const cmd = (id: string, label: string) =>
            <div className='gs-action-container'>
                <a role='button' tabIndex={0} onClick={() => this.commandRegistry.executeCommand(id)}>{label}</a>
            </div>;
        return <div className='gs-section'>
            <h3 className='gs-section-header'><i className='codicon codicon-circuit-board'></i>Control code (experimental)</h3>
            {cmd('amlbridge.newBaseline', 'New AR APC baseline')}
            {cmd('amlbridge.validate', 'Validate a baseline')}
            {cmd('amlbridge.generate4diac', 'Generate a 4diac project')}
            {cmd('amlbridge.forteTest', 'Run the headless FORTE test')}
        </div>;
    }

    protected override renderVersion(): React.ReactNode {
        return <div className='gs-section'>
            <div className='gs-action-container'>
                <p className='aml-version'>Prototype {this.applicationInfo ? this.applicationInfo.version : ''} · placeholder name and artwork · built on Eclipse Theia</p>
            </div>
        </div>;
    }
}
